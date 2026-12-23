"""Production entry and IO callbacks for the mandatory native queue driver."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack
import logging
import native_metrics
import session_capacity
from dispatch_rules import scope
from dispatch_signal import Gate, ReviewSignal, gate, queue_journal, run_folder
from lane_encoding import _encode

_LOG = logging.getLogger(__name__)


class Slots(ExitStack):
    def __init__(self):
        super().__init__()
        self.count = 0

    def enter_context(self, cm):
        value = super().enter_context(cm)
        self.count += bool(value)
        return value

    def close(self):
        try:
            super().close()
        finally:
            self.count = 0


def _validate(packed, n, deps, results, running, limit,
              worker_error, cancelled, interrupted):
    if type(packed) is not int or packed < 0:
        raise ValueError('queue drive reply is not an unsigned integer')
    done, busy = packed & 255, (packed >> 8) & 255
    lane, status = (packed >> 16) & 15, packed >> 20
    mask = (1 << n) - 1
    if status not in (1, 3, 4, 5) or (done | busy) & ~mask:
        raise ValueError('queue drive reply has invalid status or mask bits')
    if busy or lane or running or worker_error is not None:
        raise ValueError('queue drive returned with unfinished workers')
    if not set(results) <= set(deps):
        raise ValueError('queue drive returned unexpected results')
    expected = sum(1 << (item - 1) for item in results)
    if done != expected:
        raise ValueError('queue drive completion mask does not match results')
    if (status == 3) != cancelled or (status == 4) != interrupted:
        raise ValueError('queue drive terminal status does not match signals')
    if status == 1 and done != mask:
        raise ValueError('queue drive completed without all results')
    return status, done


def run_ready(deps, accepted, worker, cancel, *, capacity=None, slot=None,
              limit=2):
    """Dispatch exclusively through Rust, requiring durable assigned queues."""
    if type(limit) is not int or limit not in (2, 3):
        raise ValueError('queue parallel limit must be 2 or 3')
    if cancel.is_set():
        raise RuntimeError('cancellation already requested')
    if limit == 3 and (slot is not session_capacity.extra_slot
                       or session_capacity.parallel_limit() != 3):
        limit = 2
    accepted = dict(accepted)
    encoded = _encode(deps, accepted, set())
    if encoded is None:
        raise ValueError('invalid native queue graph')
    try:
        drive = native_metrics.require_queue_driver()
    except Exception as exc:
        raise RuntimeError('ccc-wave setup: native queue driver is unavailable') from exc
    if not callable(drive):
        raise RuntimeError('ccc-wave setup: native queue driver is unavailable')
    with scope(native_metrics.call), queue_journal(native_metrics._load) as durable:
        if durable is None:
            if run_folder() is not None:
                raise RuntimeError('ccc-wave setup: assigned queue journal is unavailable')
            durable = lambda *args: 0
        return run_drive(deps, accepted, worker, cancel, capacity, slot, limit,
                         encoded, durable, drive, Gate, ReviewSignal, gate,
                         Slots, _validate)


def run_drive(deps, accepted, worker, cancel, capacity, slot, limit,
              encoded, durable, drive, Gate, ReviewSignal, gate, slots,
              validate):
    """Drive once, drain workers, and preserve worker error precedence."""
    n, _, lo, hi, initial_done, _ = encoded
    results, running = dict(accepted), {}
    worker_error = adapter_error = None
    cancelled = interrupted = False
    pending_lane = None
    packed = None
    signal = ReviewSignal()

    def collect(done):
        nonlocal worker_error
        mask = 0
        for future in sorted(done, key=lambda item: running[item]):
            lane = running.pop(future)
            try:
                exc = future.exception()
                if exc is None:
                    results[lane] = future.result()
            except BaseException as exc_value:
                exc = exc_value
            if exc is None:
                mask |= 1 << (lane - 1)
            else:
                mask |= 1 << (8 + lane - 1)
                if worker_error is None:
                    worker_error = exc
        return mask

    def check_lane(lane):
        if not 1 <= lane <= n or lane not in deps:
            raise ValueError('queue drive lane is out of range')

    def callback(op, arg):
        nonlocal adapter_error, cancelled, interrupted, pending_lane
        if adapter_error is not None:
            return -1
        try:
            if op == 0:
                if len(running) <= 1:
                    stack.close()
                return int(bool(cancel.is_set()))
            if op == 1:
                check_lane(arg)
                outcome = gate(running, cancel, capacity, slot, stack)
                for state, code in ((Gate.OPEN, 0), (Gate.BLOCKED, 1),
                                    (Gate.STOP, 2), (Gate.COLLECT, 3)):
                    if outcome is state:
                        return code
                raise ValueError('queue gate returned an invalid state')
            if op == 2:
                if arg == 48:
                    cancelled = True
                    cancel.set()
                elif arg == 49:
                    interrupted = True
                try:
                    reply = durable(arg, n, lo, hi, initial_done, limit)
                    if type(reply) is not int or reply < 0:
                        raise ValueError('queue journal reply is not an unsigned integer')
                except Exception as exc:
                    raise RuntimeError('native queue drive failed') from exc
                if 1 <= arg <= n:
                    pending_lane = arg
                return 0
            if op == 3:
                check_lane(arg)
                if (pending_lane != arg or len(running) >= limit
                        or arg in results or arg in running.values()
                        or any(pred not in results for pred in deps[arg])):
                    raise ValueError('queue drive submitted an ineligible lane')
                inputs = {pred: results[pred] for pred in deps[arg]}
                future = signal.submit(pool, worker, arg, inputs)
                running[future] = arg
                pending_lane = None
                return 0
            if op == 4:
                if arg not in (0, 1, 2):
                    raise ValueError('queue drive wait mode is invalid')
                if not running:
                    return 0
                if arg == 2:
                    done, _ = wait(list(running), return_when=FIRST_COMPLETED)
                else:
                    done = signal.wait_for(wait, running, arg == 1)
                if done is None:
                    return 0
                mask = collect(done)
                if worker_error is not None:
                    cancel.set()
                return mask
            raise ValueError('queue drive callback operation is invalid')
        except BaseException as exc:
            adapter_error = exc
            return -1

    try:
        # Exit the executor first so workers drain before permits are released.
        with slots() as stack, ThreadPoolExecutor(max_workers=limit) as pool:
            callback_ref = drive.argtypes[5](callback)
            packed = drive(n, lo, hi, initial_done, limit, callback_ref)
    except BaseException as exc:
        if adapter_error is None:
            adapter_error = exc

    # Executor shutdown has drained every submitted worker, including workers
    # whose completion could not be reported after a callback failure.
    collect(tuple(running))
    if worker_error is not None:
        try:
            cancel.set()
        except BaseException as exc:
            if adapter_error is None:
                adapter_error = exc
        if adapter_error is not None:
            _LOG.error('queue adapter also failed: %r', adapter_error)
        raise worker_error
    if adapter_error is not None:
        raise adapter_error
    status, _ = validate(packed, n, deps, results, running, limit,
                         worker_error, cancelled, interrupted)
    if status == 0 or pending_lane is not None:
        raise ValueError('queue drive returned without a terminal state')
    if cancelled or interrupted or cancel.is_set() or status in (3, 4):
        raise RuntimeError('cancelled')
    if status == 5:
        raise RuntimeError('stalled graph: unresolved lanes with no ready work')
    return [results[lane] for lane in sorted(deps)]
