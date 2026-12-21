"""Wake a capacity wait early when a slot or memory becomes available.

The watch is only a hint: when it is unsupported or fails, nothing is signalled
and the caller's own wait stays in charge.
"""

import logging
import os
import signal
import subprocess
import sys
import threading
from contextlib import contextmanager

_LOG = logging.getLogger(__name__)
_CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resource_child.py")
# Must match resource_child.READY; the helper is executed, never imported here.
_READY = b"1"
# Isolated, no site packages, no bytecode: the helper needs only the standard
# library and its installed siblings, so skipping site keeps startup small.
_INTERPRETER_FLAGS = ("-I", "-S", "-B")


def _supported(reason):
    if reason == "slot":
        return sys.platform == "darwin" or sys.platform.startswith("linux")
    return reason == "memory" and (
        sys.platform == "darwin" or sys.platform.startswith("linux")
    )


def _spawn(reason):
    if not sys.executable:
        _LOG.debug("resource watch unavailable: no Python executable")
        return None
    try:
        return subprocess.Popen(
            [sys.executable, *_INTERPRETER_FLAGS, _CHILD, reason],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        _LOG.debug("resource watch unavailable: %s", error)
        return None


class _Listener:
    """Own one helper process and the thread reading its single result."""

    def __init__(self, child, notify):
        self.error = None
        self._child = child
        self._notify = notify
        self._stopping = threading.Event()
        self._thread = threading.Thread(
            target=self._listen, name="resource-watch", daemon=True
        )

    def start(self):
        try:
            self._thread.start()
        except RuntimeError as error:
            _LOG.debug("resource watch unavailable: %s", error)

    def _listen(self):
        # A buffered read of two bytes returns only at EOF or on excess output,
        # so anything other than exactly one ready byte is rejected.
        if self._child.stdout.read(2) != _READY or self._stopping.is_set():
            return
        try:
            self._notify()
        except BaseException as error:  # Re-raised by watch() in the consumer.
            self.error = error

    def stop(self):
        self._stopping.set()
        try:
            # Only this method reaps the child, so its pid cannot be reused here.
            self._child.kill()
        finally:
            self._child.wait()
            if self._thread.ident is not None:
                self._thread.join()
            self._child.stdin.close()
            self._child.stdout.close()
        if self._child.returncode not in (0, -signal.SIGKILL):
            _LOG.debug("resource watch helper failed: %s", self._child.returncode)


@contextmanager
def watch(reason, notify):
    """Call notify at most once, from another thread, when reason may be resolved.

    reason is "slot" or "memory"; anything unsupported is a no-op. Leaving the
    context reaps the helper and joins the thread, so notify never runs later.
    Do not leave the context while holding a lock that notify needs. An exception
    from notify is raised on exit unless the body is already raising its own.
    """
    child = _spawn(reason) if _supported(reason) else None
    if child is None:
        yield
        return
    listener = _Listener(child, notify)
    completed = False
    try:
        listener.start()
        yield
        completed = True
    finally:
        listener.stop()
        if listener.error is not None:
            if completed:
                raise listener.error
            _LOG.error("resource watch notify failed", exc_info=listener.error)
