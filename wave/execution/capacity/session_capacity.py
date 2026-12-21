"""Share one optional parallel slot across local CCC code sessions."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path

from runner_lock import exclusive


@contextmanager
def extra_slot():
    # No waiting or cleanup by PID. Kernel releases the lock even on abrupt exit.
    folder = Path.home()/'Library/Application Support/CCC/parallel-slot'
    with ExitStack() as stack:
        try:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = folder.lstat()
            if folder.is_symlink() or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise PermissionError('unsafe slot directory')
            stack.enter_context(exclusive(folder))
        except OSError:
            yield False
        else:
            yield True
