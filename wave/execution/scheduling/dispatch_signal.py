"""Review-start signal and submission gate for the ready-queue scheduler.

A signal only asks the scheduler to re-check pressure. It never means a lane is done.
"""
from concurrent.futures import FIRST_COMPLETED, Future
from enum import Enum
from functools import partial
from threading import Lock, local

_active = local()


class Gate(Enum):
    OPEN = "open"        # submit the lane
    BLOCKED = "blocked"  # memory or slot refused a second lane
    COLLECT = "collect"  # a running lane already failed; collect it first
    STOP = "stop"        # cancellation requested


class ReviewSignal:
    """One run's coalescing wake-up. Only the scheduler thread consumes it."""

    def __init__(self):
        self._lock = Lock()
        self._future = Future()

    def notify(self):
        """Raise the signal; repeats before the next take are merged."""
        with self._lock:
            if not self._future.done():
                self._future.set_result(None)

    def current(self):
        with self._lock:
            return self._future

    def take(self):
        """Consume a raised signal and re-arm. Return whether it was raised."""
        with self._lock:
            if not self._future.done():
                return False
            self._future = Future()
            return True

    def run(self, worker, lane, inputs):
        """Run a worker with this signal bound to its thread, then restore."""
        previous = getattr(_active, "signal", None)
        _active.signal = self
        try:
            return worker(lane, inputs)
        finally:
            _active.signal = previous

    def submit(self, pool, worker, lane, inputs):
        return pool.submit(partial(self.run, worker), lane, inputs)

    def wait_for(self, wait, running, blocked):
        """Return completed lanes, or None when only the signal woke a blocked wait.

        A signal raised before this call is still pending, so it is not lost.
        """
        if not blocked:
            done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            return done
        pending = self.current()
        done, _ = wait([*running, pending], return_when=FIRST_COMPLETED)
        # The caller re-checks the gate after this, so one take covers the signal.
        self.take()
        return {future for future in done if future is not pending} or None


def notify_review():
    """Signal that this worker's result is verified; no-op outside a worker."""
    signal = getattr(_active, "signal", None)
    if signal is not None:
        signal.notify()


def _has_failure(running):
    return any(future.done() and (future.cancelled() or future.exception() is not None)
               for future in running)


def gate(running, cancel, capacity, slot, stack):
    """Decide whether one ready lane may start; a granted slot is owned by stack."""
    if cancel.is_set():
        return Gate.STOP
    if _has_failure(running):
        return Gate.COLLECT
    # Only gate a second submission. Existing workers always drain.
    if running and capacity is not None and capacity() == 1:
        return Gate.BLOCKED
    if running and slot and not stack.enter_context(slot()):
        return Gate.BLOCKED
    # The gate may take time, so check both again before submitting.
    if cancel.is_set():
        return Gate.STOP
    return Gate.COLLECT if _has_failure(running) else Gate.OPEN
