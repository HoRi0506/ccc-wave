"""Explicit local evidence backup. Copies only, no deletion or execution."""
import base64
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile

from plan import digest, require
from research import unique_keys
from run_snapshot import LIMIT, hashes, private_dir, read, snapshot, validate

SCHEMA = 'wave.records.v1'


def pack(files):
    body = dict(schema=SCHEMA, hashes=hashes(files),
                data={k: base64.b64encode(v).decode('ascii') for k, v in files.items()})
    return gzip.compress(json.dumps(body, sort_keys=True).encode(), mtime=0)


def unpack(raw, expected):
    require(hashlib.sha256(raw).hexdigest() == expected, 'archive digest mismatch')
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        data = stream.read(2 * LIMIT + 1)
    require(len(data) <= 2 * LIMIT, 'oversized archive')
    body = json.loads(data, object_pairs_hook=unique_keys)
    from run_index import valid
    require(set(body) == {'schema', 'hashes', 'data'} and body['schema'] == SCHEMA
            and valid(body['hashes']) and body['hashes'].keys() == body['data'].keys(),
            'invalid archive index')
    files = {k: base64.b64decode(v, validate=True) for k, v in body['data'].items()}
    require(all(len(v) <= 1048576 for v in files.values()) and sum(map(len, files.values())) <= LIMIT
            and hashes(files) == body['hashes'], 'record mismatch')
    validate(files)
    return files


def preview(folder, days):
    with snapshot(folder, days) as files:
        size = sum(map(len, files.values()))
        return dict(state='eligible', files=len(files), bytes=size, compressed_bytes=len(pack(files)),
                    snapshot=digest(hashes(files)))


def backup(folder, days, expected, target, *, max_bytes=None):
    private_dir(target.parent)
    require(not target.is_relative_to(folder), 'choose a separate archive directory')
    with snapshot(folder, days) as files:
        require(digest(hashes(files)) == expected, 'preview changed')
        raw = pack(files)
        require(max_bytes is None or len(raw) <= max_bytes, 'archive limit reached')
        checksum = hashlib.sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            path = Path(tmp)/'records'
            with path.open('xb') as output:
                os.fchmod(output.fileno(), 0o600)
                output.write(raw)
                output.flush()
                os.fsync(output.fileno())
            require(unpack(read(path, 2 * LIMIT), checksum) == files, 'verification failed')
            os.link(path, target)
    return dict(state='copied', sha256=checksum, files=len(files), bytes=len(raw))


def restore(source, expected, target):
    private_dir(source.parent)
    private_dir(target.parent)
    files = unpack(read(source, 2 * LIMIT), expected)
    # A new evidence directory cannot be mistaken for a resumable run.
    target.mkdir(mode=0o700)
    for name, data in files.items():
        path = target/(name+'.record')
        if path.parent != target:
            path.parent.mkdir(mode=0o700, exist_ok=True)
        with path.open('xb') as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(data)
        require(read(path, 1048576) == data, 'restored record mismatch')
    return dict(state='restored', files=len(files), snapshot=digest(hashes(files)))


def command(args):
    action, *tail = args
    if action in ('archive-batch', 'archive-compact') and 2 <= len(tail) <= 33:
        from archive_batch import maintain
        return maintain(Path(tail[0]), tail[1:], compact=action == 'archive-compact')
    if action == 'archive-list':
        from storage_preview import batch
        return batch(tail)
    if action == 'archive-preview' and len(tail) == 2:
        return preview(Path(tail[0]), int(tail[1]))
    if action == 'archive-copy' and len(tail) == 4:
        return backup(Path(tail[0]), int(tail[1]), tail[2], Path(tail[3]))
    if action == 'archive-restore' and len(tail) == 3:
        return restore(Path(tail[0]), tail[1], Path(tail[2]))
    raise ValueError('invalid archive arguments')
