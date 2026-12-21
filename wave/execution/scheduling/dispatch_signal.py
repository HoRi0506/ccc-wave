"""Coalesced review/resource hints; every submission still passes the gate."""
from concurrent.futures import FIRST_COMPLETED, Future
from contextlib import ExitStack, contextmanager
from enum import Enum
from functools import partial
import logging
from pathlib import Path
import sys
from threading import Lock, local

_active = local()
_scheduler = local()
_LOG = logging.getLogger(__name__)


@contextmanager
def scheduler_context(peers):
    """Bind display ownership only to the dispatching scheduler thread."""
    previous = getattr(_scheduler, 'state', None)
    _scheduler.state = dict(peers=peers, blocked=None, retried=set())
    try:
        yield
    finally:
        _scheduler.state = previous


class Gate(Enum):
    OPEN = 'open'
    BLOCKED = 'blocked'
    COLLECT = 'collect'
    STOP = 'stop'


def _observe(reason):
    """Snapshot eligibility at refusal, before display can release a resource."""
    try:
        if reason == 'memory':
            if sys.platform != 'darwin':
                return False
            import memory_pressure
            return memory_pressure.mac_level() in (2, 4)
        import runner_lock
        return runner_lock.busy(Path.home() / 'Library/Application Support/CCC/parallel-slot')
    except Exception as error:
        # Optional probes must not replace the existing completion/review wait.
        _LOG.debug('resource probe unavailable: %s', type(error).__name__)
        return None


def _blocked(running, cancel, reason):
    state = getattr(_scheduler, 'state', None)
    if state is None or len(running) != 1:
        return None
    future = next(iter(running))
    observed = _observe(reason)
    state['blocked'] = (future, reason, observed is True, cancel)
    return observed


class ReviewSignal:
    """One run's coalescing wake-up. Only the scheduler thread consumes it."""

    def __init__(self):
        self._lock = Lock()
        self._future = Future()
        self._watch_key = None
        self._spent = set()

    def notify(self):
        """Merge hints; a resource hint spends this future/reason's watch."""
        with self._lock:
            if self._watch_key is not None and getattr(_active, 'signal', None) is not self:
                self._spent.add(self._watch_key)
            if not self._future.done():
                self._future.set_result(None)

    def current(self):
        with self._lock:
            return self._future

    def take(self):
        with self._lock:
            if not self._future.done():
                return False
            self._future = Future()
            return True

    def run(self, worker, lane, inputs):
        previous = getattr(_active, 'signal', None)
        _active.signal = self
        try:
            return worker(lane, inputs)
        finally:
            _active.signal = previous

    def submit(self, pool, worker, lane, inputs):
        return pool.submit(partial(self.run, worker), lane, inputs)

    def _wait(self, wait, running):
        pending = self.current()
        done, _ = wait([*running, pending], return_when=FIRST_COMPLETED)
        self.take()
        # Completion (including failure/cancellation) wins over either hint.
        return ({future for future in done if future is not pending}
                | {future for future in running if future.done()}) or None

    def wait_for(self, wait, running, blocked):
        """Decorate only a blocked wait; hints always return to the gate."""
        if not blocked:
            done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            return done
        state = getattr(_scheduler, 'state', None)
        detail = state['blocked'] if state is not None else None
        if detail is None or len(running) != 1 or detail[0] not in running:
            return self._wait(wait, running)
        future, reason, eligible, cancel = detail
        key = (future, reason)
        try:
            with ExitStack() as contexts:
                if future.done():
                    return {future}
                if cancel.is_set():
                    return None
                peers = state['peers']
                lock_type = type(getattr(peers, 'lock', None))
                if hasattr(lock_type, '__enter__') and hasattr(lock_type, '__exit__'):
                    import wait_display
                    contexts.enter_context(wait_display.show(peers, running[future], reason))
                if future.done():
                    return {future}
                if cancel.is_set():
                    return None
                with self._lock:
                    watch = eligible and key not in self._spent
                    if watch:
                        self._watch_key = key
                if watch:
                    import resource_watch
                    # Use the refusal snapshot: release during show must wake us.
                    contexts.enter_context(resource_watch.watch(reason, self.notify))
                if future.done():
                    return {future}
                if cancel.is_set():
                    return None
                return self._wait(wait, running)
        finally:
            # ExitStack first joins the listener, preventing late notifications.
            with self._lock:
                self._watch_key = None


def notify_review():
    """Signal this worker's review transition; no-op outside a worker."""
    signal = getattr(_active, 'signal', None)
    if signal is not None:
        signal.notify()


def _has_failure(running):
    return any(future.done() and (future.cancelled() or future.exception() is not None)
               for future in running)


def gate(running, cancel, capacity, slot, stack):
    """Decide whether one ready lane may start; stack owns granted slots."""
    state = getattr(_scheduler, 'state', None)
    if state is not None:
        state['blocked'] = None
    if cancel.is_set():
        return Gate.STOP
    if _has_failure(running):
        return Gate.COLLECT
    if running and capacity is not None and capacity() == 1:
        _blocked(running, cancel, 'memory')
        return Gate.BLOCKED
    if running and slot and not stack.enter_context(slot()):
        observed = _blocked(running, cancel, 'slot')
        if state is not None and observed is False:
            import session_capacity
            future = next(iter(running))
            if slot is session_capacity.extra_slot and future not in state['retried']:
                # A release between refusal and busy() needs one immediate retry.
                state['retried'].add(future)
                return gate(running, cancel, capacity, slot, stack)
        return Gate.BLOCKED
    if cancel.is_set():
        return Gate.STOP
    return Gate.COLLECT if _has_failure(running) else Gate.OPEN
