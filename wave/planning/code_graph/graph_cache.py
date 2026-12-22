"""Session-local analysis cache; source snapshots remain authoritative."""
import hashlib
import json
import logging
import os
import secrets
import stat
from pathlib import Path

import session_scope

_SCHEMA, _SOURCE_LIMIT, _CACHE_LIMIT = 1, 81920, 512 * 1024
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
_DIRECTORY = _READ | os.O_DIRECTORY
_ERRORS = (OSError, ValueError, TypeError, RecursionError, RuntimeError)
_LOG = logging.getLogger(__name__)


def _hex(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate cache field")
        result[key] = value
    return result


def _read(fd, limit):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        raise ValueError("invalid file type or size")
    chunks, total = [], 0
    while total <= limit:
        block = os.read(fd, min(65536, limit + 1 - total))
        if not block:
            return b"".join(chunks)
        chunks.append(block)
        total += len(block)
    raise ValueError("file exceeds size limit")


def _trusted(info, directory=False):
    if directory:
        valid = stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o022
    else:
        valid = stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1
    if not valid or info.st_uid != os.geteuid():
        raise ValueError("unsafe cache metadata")


def _scope():
    fd = None
    try:
        token = session_scope.session()
        if not _hex(token):
            return None
        directory = Path(session_scope.location(create=True)).parent
        fd = os.open(directory, _DIRECTORY)
        _trusted(os.fstat(fd), directory=True)
        return fd, token, "graph-cache-v1-" + token + ".json"
    except _ERRORS as exc:
        if fd is not None:
            os.close(fd)
        _LOG.debug("Graph cache unavailable (%s)", type(exc).__name__)
        return None


def _load(directory, filename, root_key, token):
    try:
        fd = os.open(filename, _READ, dir_fd=directory)
        try:
            _trusted(os.fstat(fd))
            data = _read(fd, _CACHE_LIMIT)
        finally:
            os.close(fd)
        payload = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
        if type(payload) is not dict or set(payload) != {"schema", "root", "session", "rows", "checksum"}:
            raise ValueError("invalid cache envelope")
        checksum = payload.pop("checksum")
        if not _hex(checksum) or checksum != hashlib.sha256(_encode(payload)).hexdigest():
            raise ValueError("invalid cache checksum")
        if type(payload["schema"]) is not int or payload["schema"] != _SCHEMA:
            raise ValueError("invalid cache schema")
        if payload["root"] != root_key or payload["session"] != token:
            raise ValueError("cache context mismatch")
        rows = payload["rows"]
        if type(rows) is not dict or len(rows) > 12:
            raise ValueError("invalid cache rows")
        for key, row in rows.items():
            if not _hex(key) or type(row) is not dict or set(row) != {"keys", "refs", "unknown"}:
                raise ValueError("invalid cache row")
            if type(row["unknown"]) is not bool or not row["keys"]:
                raise ValueError("invalid analysis metadata")
            for field in ("keys", "refs"):
                values = row[field]
                if type(values) is not list or any(not _hex(v) for v in values) or values != sorted(set(values)):
                    raise ValueError("invalid analysis digests")
        return rows
    except FileNotFoundError:
        return {}
    except _ERRORS as exc:
        _LOG.debug("Graph cache ignored (%s)", type(exc).__name__)
        return {}


def _store(directory, filename, root_key, token, rows):
    temporary, fd = None, None
    try:
        payload = {"schema": _SCHEMA, "root": root_key, "session": token, "rows": rows}
        payload["checksum"] = hashlib.sha256(_encode(payload)).hexdigest()
        data = _encode(payload)
        if len(data) > _CACHE_LIMIT:
            raise ValueError("cache snapshot too large")
        _trusted(os.fstat(directory), directory=True)
        try:
            info = os.stat(filename, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            _trusted(info)
        candidate = "." + filename + "." + secrets.token_hex(16)
        fd = os.open(candidate, _READ | os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
        temporary = candidate
        os.fchmod(fd, 0o600)
        pending = memoryview(data)
        while pending:
            written = os.write(fd, pending)
            if written <= 0:
                raise OSError("incomplete cache write")
            pending = pending[written:]
        os.fsync(fd)
        os.close(fd)
        fd = None
        os.replace(temporary, filename, src_dir_fd=directory, dst_dir_fd=directory)
        temporary = None
    except _ERRORS as exc:
        _LOG.debug("Graph cache write skipped (%s)", type(exc).__name__)
    finally:
        if fd is not None:
            os.close(fd)
        if temporary is not None:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
            except OSError as exc:
                _LOG.debug("Graph cache temporary cleanup failed (%s)", type(exc).__name__)


def _source(root, name, expected):
    parts = Path(name).parts
    if not parts or Path(name).is_absolute() or ".." in parts:
        raise ValueError("invalid source name")
    directory = os.open(root, _DIRECTORY)
    try:
        for part in parts[:-1]:
            next_directory = os.open(part, _DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = next_directory
        fd = os.open(parts[-1], _READ, dir_fd=directory)
    finally:
        os.close(directory)
    try:
        data = _read(fd, _SOURCE_LIMIT)
    finally:
        os.close(fd)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("source snapshot changed")
    return data.decode("utf-8-sig")


def _analyze(root, name, expected, analyze):
    found, refs, unknown = analyze(name, _source(root, name, expected))
    if type(unknown) is not bool:
        raise TypeError("analysis unknown flag must be boolean")
    path = Path(name)
    keys = {path.name, path.stem, *found}
    if path.suffix == ".py":
        parts = list(path.with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        if parts:
            keys.add(".".join(parts))
    return {"keys": sorted({_digest(key) for key in keys}),
            "refs": sorted({_digest(ref) for ref in refs}), "unknown": unknown}


def edges(root, names, hashes, analyze):
    """Return ordered dependencies, uncertain names, and reused analysis count.

    Cache failures are misses; source and analysis errors propagate.
    """
    import native_rows

    if not 1 <= len(names) <= 12 or len(set(names)) != len(names):
        raise ValueError("expected one to twelve unique names")
    if any(not isinstance(name, str) or not _hex(hashes[name]) for name in names):
        raise ValueError("invalid name or snapshot digest")
    root_key = hashlib.sha256(os.fsencode(root)).hexdigest()
    handle = _scope()
    try:
        if handle is None:
            previous, token = {}, ""
        else:
            directory, token, filename = handle
            previous = _load(directory, filename, root_key, token)
        keys = [_digest("\0".join((str(_SCHEMA), root_key, token, name, hashes[name]))) for name in names]
        reuse, changed = native_rows.decision(keys, previous)
        current, rows, hits = {}, [], 0
        for index, name in enumerate(names):
            key = keys[index]
            if reuse & (1 << index):
                row = previous[key]
                hits += 1
            else:
                row = _analyze(root, name, hashes[name], analyze)
            current[key] = row
            rows.append(row)
        masks = native_rows.dependencies(rows)
        graph = {name: [other for j, other in enumerate(names) if masks[i] & (1 << j)]
                 for i, name in enumerate(names)}
        uncertain = [name for name, row in zip(names, rows) if row["unknown"]]
        if handle is not None and changed:
            _store(directory, filename, root_key, token, current)
        return graph, uncertain, hits
    finally:
        if handle is not None:
            os.close(handle[0])
