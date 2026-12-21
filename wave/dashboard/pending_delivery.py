"""Per-conversation recovery pointers. No task text, credentials or model calls."""
import json
import os
from pathlib import Path
import stat
import sys

from plan import digest, load, save
from session_scope import location, session

POINTER_LIMIT = 65536


def directory():
    return location(create=True).with_suffix('.pending')


def note(folder, receipt, status):
    if not session():
        return
    try:
        base = directory()
        if status == 'pending':
            base.mkdir(mode=0o700, exist_ok=True)
        if not safe(base):
            return
        path = base / digest(str(folder))
        if status != 'pending':
            path.unlink(missing_ok=True)
        elif not path.exists() and len(list(base.iterdir())) < 32:
            save(path, dict(folder=str(folder), receipt=digest(receipt)))
    except (ValueError, OSError):
        pass


def safe(base):
    return (base.is_dir() and base.resolve() == base and base.stat().st_uid == os.getuid()
            and not base.stat().st_mode & 0o077)


def warn():
    # Deliberately generic: paths and error details stay private.
    print('Dashboard: pending receipt needs review.', file=sys.stderr)


def pointers(base):
    """Up to 32 regular pointers, oldest first. Concurrent removal is normal."""
    try:
        if not safe(base):
            return []
        entries = list(base.iterdir())
    except FileNotFoundError:
        return []
    except OSError:
        warn()
        return []
    found = []
    rejected = False
    for path in entries:
        try:
            info = path.lstat()
        except FileNotFoundError:
            # Another terminal confirmed this receipt after the listing.
            continue
        except OSError:
            rejected = True
            continue
        if stat.S_ISREG(info.st_mode):
            found.append((info.st_mtime_ns, path.name, path))
        else:
            rejected = True
    if rejected:
        warn()
    return [path for _, _, path in sorted(found)[:32]]


def read_pointer(path, rotate=False):
    """Check, touch and parse one opened entry, so a path swap cannot redirect us."""
    # NONBLOCK keeps a swapped-in FIFO from hanging setup.
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError('pointer is not a regular file')
        if rotate:
            os.utime(descriptor)
        data = os.read(descriptor, POINTER_LIMIT + 1)
    finally:
        os.close(descriptor)
    if len(data) > POINTER_LIMIT:
        raise ValueError('pointer is too large')
    return json.loads(data)


def resume(viewer):
    if not viewer or not session() or 'CCC_LIVE_SOCKET' in os.environ:
        return
    from controller import private
    import flow
    from completion import sync
    selected = pointers(directory())
    if not selected:
        return
    os.environ['CCC_LIVE_SOCKET'] = viewer[1]
    try:
        # Bound work per setup even if the viewer has become unresponsive.
        attempts = 0
        for path in selected:
            try:
                try:
                    # Rotate stale pointers so a missing run cannot starve later receipts.
                    link = read_pointer(path, rotate=True)
                except FileNotFoundError:
                    # The pointer itself was removed by a concurrent confirmation.
                    continue
                folder = Path(link['folder'])
                if path.name != digest(str(folder)) or not folder.is_absolute():
                    continue
                try:
                    folder.lstat()
                except FileNotFoundError:
                    # Drop only our pointer for a vanished local temporary run.
                    # Other locations may be removable volumes currently offline.
                    if (folder.is_relative_to('/private/tmp') and folder.resolve()==folder
                            and not os.path.lexists(folder)):
                        path.unlink(missing_ok=True)
                    continue
                private(folder)
                if link['receipt'] != digest(load(folder/'finished.json')):
                    continue
                try:
                    current = read_pointer(path)
                except FileNotFoundError:
                    # Confirmed elsewhere while we were validating: do not replay.
                    continue
                if current != link:
                    # Rewritten while we were validating: leave it for the next setup.
                    continue
                attempts += 1
                state = sync(folder,flow.finish)
                if state['delivery'] == 'pending':
                    break
            except (ValueError, OSError, KeyError, TypeError):
                warn()
            if attempts >= 2:
                break
    finally:
        os.environ.pop('CCC_LIVE_SOCKET',None)
