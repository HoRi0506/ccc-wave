"""Event-driven local directory notifications."""

import os
import select
from contextlib import closing, contextmanager


@contextmanager
def watch(paths, owner_pipe=None):
    """Yield a blocking wait callable after registering all directories."""
    import sys
    if sys.platform == "linux":
        from linux_events import watch as linux_watch
        with linux_watch(paths, owner_pipe) as wait:
            yield wait
        return
    fds = []
    failure = None
    try:
        with closing(select.kqueue()) as queue:
            try:
                changes = []
                for path in paths:
                    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                    fds.append(fd)
                    changes.append(select.kevent(
                        fd,
                        filter=select.KQ_FILTER_VNODE,
                        flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                        fflags=(select.KQ_NOTE_WRITE | select.KQ_NOTE_DELETE
                                | select.KQ_NOTE_RENAME),
                    ))
                if owner_pipe is not None:
                    changes.append(select.kevent(owner_pipe, filter=select.KQ_FILTER_READ,
                                                  flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR))
                queue.control(changes, 0, 0)

                def wait():
                    events = queue.control(None, 1, None)
                    if any(event.filter == select.KQ_FILTER_READ for event in events):
                        raise BrokenPipeError('queue owner exited')
                    return events

                yield wait
            except BaseException as exc:
                failure = (exc, exc.__traceback__)
            finally:
                for fd in reversed(fds):
                    try:
                        os.close(fd)
                    except BaseException as exc:
                        if failure is None:
                            failure = (exc, exc.__traceback__)
    except BaseException as exc:
        if failure is None:
            failure = (exc, exc.__traceback__)
    if failure is not None:
        exc, traceback = failure
        raise exc.with_traceback(traceback)
