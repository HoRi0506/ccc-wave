"""Coalesced review/resource hints; every submission still passes the gate."""
from concurrent.futures import FIRST_COMPLETED, Future
from contextlib import ExitStack, contextmanager
from enum import Enum
from functools import partial
import logging
import os
from pathlib import Path
import struct
import sys
from threading import Lock, local

import dispatch_rules

_active, _scheduler = local(), local()
_LOG = logging.getLogger(__name__)


@contextmanager
def scheduler_context(peers, *, assigned=False):
    """Bind display and run-folder ownership only to the scheduler thread."""
    previous = getattr(_scheduler, 'state', None)
    folder = getattr(peers, 'folder', None) if assigned else None
    _scheduler.state = dict(peers=peers, blocked=None, retried=set(),
                            folder=folder if isinstance(folder, Path) else None)
    try:
        yield
    finally:
        _scheduler.state = previous


def run_folder():
    """Return this thread's assigned run folder, or None outside such a run."""
    state = getattr(_scheduler, 'state', None)
    return None if state is None else state.get('folder')


@contextmanager
def queue_journal(load):
    """Own the durable journal; yield None only without a folder or binding."""
    folder = run_folder()
    call = (load() or {}).get('ccc_queue_journal') if folder and load else None
    if call is None:
        yield None
        return
    path = os.fsencode(folder.absolute())
    begun, probe, owner, cached, clean = False, None, None, -1, False

    def send(event, graph):
        data = struct.pack('<5qB', *graph, event) + path
        if b'\0' in path or not 42 <= len(data) <= 4137:
            raise ValueError('invalid queue journal folder')
        return call(data, len(data))

    def record(event, *graph):
        nonlocal begun, probe, owner, cached
        valid = type(event) is int and ((0 < event < 50 or event == 255) if begun else event == 0)
        if not valid or (begun and graph != owner):  # A failed create leaves no owner.
            raise ValueError('invalid queue journal event or graph')
        if event == 0:
            begun = True  # Before sending: a failed create is never retried.
            probe = send(249, graph)
            if type(probe) is not int or probe not in (-1, 659):
                raise ValueError('unknown queue journal protocol')
        if probe == 659:
            if event == 255:
                return cached
            event = event + 128 if event else 250
        packed = send(event, graph)
        if packed >= 0:
            owner, cached = graph, packed
        return packed

    try:
        yield record
        clean = True
    finally:
        if probe == 659 and owner is not None and send(251, owner) != 0:
            _LOG.error('queue journal release failed')
            if clean:  # Otherwise the original failure is already propagating.
                raise RuntimeError('queue journal release failed')


class Gate(Enum):
    OPEN = 'open'
    BLOCKED = 'blocked'
    COLLECT = 'collect'
    STOP = 'stop'


_GATES = (Gate.OPEN, Gate.BLOCKED, Gate.COLLECT, Gate.STOP, Gate.BLOCKED)  # Last: RETRY.


def _observe(reason):
    """Snapshot eligibility at refusal, before display can release a resource."""
    try:
        if reason == 'memory':
            if sys.platform == 'linux':
                return True  # Already refused; resource_watch registers, then rechecks.
            if sys.platform != 'darwin':
                return False
            import memory_pressure
            return memory_pressure.mac_level() in (2, 4)
        import runner_lock
        return runner_lock.busy(Path.home() / 'Library/Application Support/CCC/parallel-slot')
    except Exception as error:  # Optional probes must not replace the existing wait.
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


def _checkpoint(future, cancel):
    return dispatch_rules.decision(1, 2 if future.done() else 1 if cancel.is_set() else 0, 0)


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
        self.take()  # Completion (including failure/cancellation) wins over either hint.
        return ({future for future in done if future is not pending}
                | {future for future in running if future.done()}) or None

    def wait_for(self, wait, running, blocked):
        """Decorate only a blocked wait; hints always return to the gate."""
        if not blocked:
            return wait(list(running), return_when=FIRST_COMPLETED)[0]
        state = getattr(_scheduler, 'state', None)
        detail = state['blocked'] if state is not None else None
        if detail is None or len(running) != 1 or detail[0] not in running:
            return self._wait(wait, running)
        future, reason, eligible, cancel = detail
        key = (future, reason)
        try:
            with ExitStack() as contexts:
                for stage in range(3):  # Check before display, watch, and waiting.
                    action = _checkpoint(future, cancel)
                    if action in (2, 3):
                        return {future} if action == 2 else None
                    if stage == 0:
                        peers = state['peers']
                        lock_type = type(getattr(peers, 'lock', None))
                        if hasattr(lock_type, '__enter__') and hasattr(lock_type, '__exit__'):
                            import wait_display
                            contexts.enter_context(wait_display.show(peers, running[future], reason))
                    elif stage == 1:
                        with self._lock:
                            watch = eligible and key not in self._spent
                            if watch:
                                self._watch_key = key
                        if watch:  # Refusal snapshot: release during show must wake us.
                            import resource_watch
                            contexts.enter_context(resource_watch.watch(reason, self.notify))
                return self._wait(wait, running)
        finally:  # ExitStack first joins the listener, preventing late notifications.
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


def _interruption(running, cancel):
    """Probe cancellation, then failure only if not cancelled; 0 means open."""
    flags = 1 if cancel.is_set() else 2 if _has_failure(running) else 0
    return dispatch_rules.decision(0, flags, 0)


def gate(running, cancel, capacity, slot, stack):
    """Decide whether one ready lane may start; stack owns granted slots."""
    held = getattr(stack, 'count', 0)
    state = getattr(_scheduler, 'state', None)
    if state is not None:
        state['blocked'] = None
    action = _interruption(running, cancel)
    if action:
        return _GATES[action]
    if running and capacity is not None and capacity() == 1:
        _blocked(running, cancel, 'memory')
        return _GATES[dispatch_rules.decision(0, 4, 0)]
    if (running and slot and len(running) > held
            and not stack.enter_context(slot())):
        observed = _blocked(running, cancel, 'slot')
        retry = 0
        if observed is False:  # Only reported with a bound scheduler state.
            import session_capacity
            future = next(iter(running))
            retry = int(slot is session_capacity.extra_slot and future not in state['retried'])
        action = dispatch_rules.decision(0, 8, retry)
        if retry and action == 4:  # Released between refusal and busy(): retry once.
            state['retried'].add(future)
            return gate(running, cancel, capacity, slot, stack)
        return _GATES[action]
    return _GATES[_interruption(running, cancel)]  # Probes may take time: check again.
