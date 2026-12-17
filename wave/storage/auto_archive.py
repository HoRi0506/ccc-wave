"""Optional local copies after successful delivery. Never walk a project or remove a run."""
import fcntl
import json
import os
from pathlib import Path

from archive_batch import maintain
from completion import persist
from plan import require
from retention_window import older
from run_snapshot import opened, private_dir, read
import storage_settings

KEEP = 32
MAX_PENDING = 512


def enabled(policy):
    flag = storage_settings.PATH.with_name('auto-archive.json')
    if not os.path.lexists(flag):
        return False
    private_dir(flag.parent)
    return policy['days'] >= 1 and json.loads(read(flag, 4096)) == policy


def advance(base, folder):
    index = base/'auto-queue.json'
    records = dict(json.loads(read(index, 1048576))) if os.path.lexists(index) else {}
    require(isinstance(records, dict) and len(records) <= MAX_PENDING and
            all(isinstance(name, str) and type(tick) is int for name,tick in records.items()),
            'invalid archive queue')
    private_dir(folder)
    record = json.loads(read(folder/'plan.json', 1048576))
    if record.get('revision', 1) != 1 or record['plan']['mode'] != 'code':
        return dict(state='protected', automatic_deletion=False)
    # Only observed, delivered runs enter the queue. Snapshot verification
    # independently checks approvals, locks, age and eligibility before copying.
    records[str(folder)] = (folder/'finished.json').stat().st_mtime_ns
    overflow = len(records) > MAX_PENDING
    if overflow:
        del records[older(records.items(), KEEP)[0]]
    eligible = set(older(records.items(), KEEP))
    selected = [name for name in records if name in eligible][:4]
    result = dict(state='protected', automatic_deletion=False)
    if selected:
        dest = base/'auto-archives'
        dest.mkdir(mode=0o700, exist_ok=True)
        report = maintain(dest, selected)
        for item in report['items']:
            name = selected[item['position']-1]
            tick = records.pop(name)
            if item['state'] not in ('copied','exists'):
                records[name] = tick
        result.update(state='checked', states=report['totals']['states'],
                      archive_bytes=report['archive_bytes'], limit_bytes=report['limit_bytes'])
    result.update(tracked=len(records), queue_limit=MAX_PENDING, dropped_from_queue=overflow,
                  waiting=max(0, len(records)-KEEP))
    # Store as pairs to preserve retry order under canonical serialization.
    persist(index, list(records.items()))
    return result


def after(action, folder, result):
    if (action not in ('finish','finish-trusted') or result.get('state') != 'verified'
            or result.get('delivery') != 'confirmed' or result.get('replayed')):
        return
    try:
        base = storage_settings.PATH.parent
        if not os.path.lexists(base/'auto-archive.json'):
            return
        private_dir(base)
        fd = opened(base, True)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if enabled(storage_settings.settings()):
                result['archive'] = advance(base, Path(folder))
        finally:
            os.close(fd)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, OverflowError):
        result['archive'] = dict(state='deferred', automatic_deletion=False)
