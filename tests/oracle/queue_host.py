"""Replay-driven ready queue with a shared compatibility execution loop."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack
import logging

from dispatch_signal import Gate, ReviewSignal, gate, queue_journal
import dispatch_rules
from lane_encoding import _encode

try:
    import native_metrics
except ImportError:
    native_metrics = None

MAX_CONCURRENT = 2
_INSPECT = 255  # Durable read-back event; it never appends.
_LOG = logging.getLogger(__name__)


class _Slots(ExitStack):
    """Keep permits until the running batch shrinks to one worker."""

    def __init__(self):
        super().__init__()
        self.count = 0

    def enter_context(self, context):
        granted = super().enter_context(context)
        if granted:
            self.count += 1
        return granted

    def close(self):
        try:
            super().close()
        finally:
            self.count = 0


def _compatibility(deps, results, running, limit, error, cancelled, interrupted):
    if error is not None:
        return 2, 0
    if interrupted:
        return 4, 0
    if cancelled:
        return 3, 0
    if all(lane in results for lane in deps):
        return 1, 0
    if len(running) < limit:
        busy = set(running.values())
        for lane in sorted(deps):
            if (lane not in results and lane not in busy
                    and all(pred in results for pred in deps[lane])):
                return 0, lane
    return (0 if running else 5), 0


def _validate(packed, n, deps, results, running, limit,
              error, cancelled, interrupted):
    """Check observed state and the proposed lane without choosing a lane."""
    if type(packed) is not int or packed < 0:
        raise ValueError('queue replay reply is not an unsigned integer')
    done = sum(1 << (lane - 1) for lane in results)
    busy = sum(1 << (lane - 1) for lane in running.values())
    lane, status = (packed >> 16) & 15, packed >> 20
    if ((packed & 255) != done or ((packed >> 8) & 255) != busy
            or done & busy or lane > n or status not in range(6)):
        raise ValueError('queue replay reply contradicts observed state')
    expected = (2 if error is not None else 4 if interrupted else
                3 if cancelled else 1 if done == (1 << n) - 1 else None)
    if ((expected is not None and status != expected)
            or (expected is None and status not in (0, 5))):
        raise ValueError('queue replay reply contradicts terminal evidence')
    if status:
        if lane or (status in (1, 5) and busy):
            raise ValueError('queue replay terminal reply contains runnable work')
    elif lane:
        if (len(running) >= limit or (done | busy) & (1 << (lane - 1))
                or any(pred not in results for pred in deps[lane])):
            raise ValueError('queue replay proposed an ineligible lane')
    elif not running:
        raise ValueError('queue replay active reply cannot make progress')
    return status, lane


def run_ready(deps, accepted, worker, cancel, *, capacity=None, slot=None,
              limit=MAX_CONCURRENT):
    """Run ready lanes, preserving ordered failures and draining before raise."""
    native = None if native_metrics is None else native_metrics.call
    if type(limit) is not int or limit not in (2, 3):
        raise ValueError('parallel limit must be 2 or 3')
    if limit == 3:
        from session_capacity import extra_slot, parallel_limit
        if slot is not extra_slot or parallel_limit() != 3:
            limit = MAX_CONCURRENT
    if cancel.is_set():
        raise RuntimeError('cancellation already requested')
    with (dispatch_rules.scope(native),
          queue_journal(getattr(native_metrics, '_load', None)) as durable):
        return _run(deps, accepted, worker, cancel, capacity, slot, limit,
                    native, Gate, ReviewSignal, gate, durable)


def _run(deps, accepted, worker, cancel, capacity, slot, limit,
         native, Gate, ReviewSignal, gate, durable=None):
    results, running = dict(accepted), {}
    encoded = _encode(deps, results, set())
    if durable is not None and encoded is None:
        raise RuntimeError('assigned graph cannot be recorded in the queue journal')
    if durable is not None and encoded is not None:
        from queue_callbacks import get_driver, run_drive
        drive = get_driver(native_metrics)
        if drive is not None:
            return run_drive(deps, results, worker, cancel, capacity, slot,
                             limit, encoded, durable, drive, Gate, ReviewSignal,
                             gate, _Slots, _validate)
    use_native = (durable is not None or native is not None) and encoded is not None
    journal = bytearray(24)
    length = 0
    reply = (0, 0)
    replay_error = error = None
    cancelled = interrupted = False
    if encoded is not None:
        n, _, lo, hi, initial_done, _ = encoded

    def replay(event):
        nonlocal length
        if event is not None:
            if length == len(journal):
                raise ValueError('queue replay journal overflow')
            journal[length] = event
            length += 1
        words = [int.from_bytes(journal[i:i + 8], 'little', signed=True)
                 for i in (0, 8, 16)]
        return native('ccc_queue_replay', n, lo, hi, initial_done, limit, *words)

    def update(event=None, *, initial=False, intent=None):
        nonlocal reply, replay_error, use_native
        if not use_native or replay_error is not None:
            return
        try:
            if durable is not None:
                # Event 0 creates exclusively, so an old journal is an error.
                packed = durable(0 if initial else event,
                                 n, lo, hi, initial_done, limit)
            else:
                packed = replay(event)
                if initial and packed is None:
                    use_native = False
                    return
            observed = running if intent is None else {**running, None: intent}
            reply = _validate(packed, n, deps, results, observed, limit,
                              error, cancelled, interrupted)
        except Exception as exc:
            replay_error = exc

    def state():
        if use_native:
            return reply
        return _compatibility(deps, results, running, limit, error,
                              cancelled, interrupted)

    def note_cancel():
        nonlocal cancelled
        if not cancelled:
            cancelled = True
            update(48)

    update(initial=True)
    stopping = replay_error is not None
    signal = ReviewSignal()
    with ThreadPoolExecutor(max_workers=limit) as pool, _Slots() as stack:
        while True:
            if len(running) <= 1:
                stack.close()
            gate_state = Gate.OPEN
            if not stopping:
                if cancel.is_set():
                    note_cancel()
                while replay_error is None:
                    status, lane = state()
                    if status:
                        stopping = True
                        break
                    if len(running) >= limit or not lane:
                        break
                    gate_state = gate(running, cancel, capacity, slot, stack)
                    if gate_state is Gate.STOP:
                        note_cancel()
                        stopping = True
                        break
                    if gate_state is Gate.COLLECT:
                        interrupted = True
                        update(49)
                        stopping = True
                        break
                    if gate_state is not Gate.OPEN:
                        break
                    inputs = {pred: results[pred] for pred in deps[lane]}
                    if durable is not None:
                        # Never launch a worker before its busy bit is recorded.
                        update(lane, intent=lane)
                        if replay_error is not None:
                            break
                    future = signal.submit(pool, worker, lane, inputs)
                    running[future] = lane
                    update(lane if durable is None else _INSPECT)
                stopping = stopping or replay_error is not None
            if not running:
                break
            if stopping:
                done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            else:
                done = signal.wait_for(wait, running, gate_state is Gate.BLOCKED)
            if done is None:
                continue
            was_stopping = stopping
            for future in sorted(done, key=lambda item: running[item]):
                lane = running.pop(future)
                try:
                    exc = future.exception()
                    if exc is None:
                        results[lane] = future.result()
                except BaseException as exc_value:
                    exc = exc_value
                if exc is not None and error is None:
                    error = exc
                update((16 if exc is None else 32) + lane)
            if error is not None:
                cancel.set()
                note_cancel()
                stopping = True
            elif not was_stopping and replay_error is None and cancel.is_set():
                note_cancel()
            stopping = (stopping or replay_error is not None or state()[0] != 0)
    if error is not None:
        if durable is not None and replay_error is not None:
            _LOG.error('queue journal also failed: %r', replay_error)
        raise error
    if replay_error is not None:
        raise RuntimeError('native queue replay failed') from replay_error
    if cancelled or interrupted or cancel.is_set():
        raise RuntimeError('cancelled')
    if state()[0] == 5:
        raise RuntimeError('stalled graph: unresolved lanes with no ready work')
    return [results[lane] for lane in sorted(deps)]
