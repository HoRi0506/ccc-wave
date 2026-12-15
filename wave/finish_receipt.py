"""Completion delivery contract."""

import errno
import json
import os
import re
import stat
import tempfile


def _validate(receipt):
    if type(receipt) is not dict:
        raise ValueError("receipt must be a dict")
    value = receipt.copy()
    if set(value) != {"head", "result", "status"}:
        raise ValueError("invalid receipt keys")
    for key in ("head", "result"):
        if type(value[key]) is not str or re.fullmatch(r"[0-9a-f]{64}", value[key]) is None:
            raise ValueError("invalid digest")
    if type(value["status"]) is not str or value["status"] not in ("verified", "anchor"):
        raise ValueError("invalid status")
    return value


def _unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON key")
        value[key] = item
    return value


def _check_existing(path, expected):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.EMLINK):
            raise ValueError("finished.json is a symbolic link") from exc
        try:
            info = os.lstat(path)
        except OSError:
            raise exc
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("finished.json is not a regular file") from exc
        raise
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
            raise ValueError("invalid finished.json file")
        content = bytearray()
        while len(content) <= 4096:
            block = os.read(fd, 4097 - len(content))
            if not block:
                break
            content.extend(block)
        if not content or len(content) > 4096:
            raise ValueError("invalid finished.json size")
    finally:
        os.close(fd)
    try:
        actual = json.loads(content.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid finished.json JSON") from exc
    if type(actual) is not dict or actual != expected:
        raise ValueError("finished.json differs from receipt")


def record(folder, receipt):
    """Publish once; return False for an identical existing JSON object."""
    expected = _validate(receipt)
    content = json.dumps(expected, sort_keys=True, separators=(",", ":")).encode("utf-8")
    destination = folder / "finished.json"
    fd, temporary = tempfile.mkstemp(prefix=".finished-", dir=folder)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            fd = None
            stream.write(content)
        try:
            os.link(temporary, destination)
        except FileExistsError:
            _check_existing(destination, expected)
            return False
        return True
    finally:
        try:
            if fd is not None:
                os.close(fd)
        finally:
            os.unlink(temporary)
