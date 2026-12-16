"""Bounded-parallel ready-queue scheduler for small prevalidated DAGs.

Public API: run_ready(deps, accepted, worker, cancel).
"""
from contextlib import ExitStack
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

MAX_CONCURRENT = 2


def _next_ready(deps, results, running_lanes):
    """Return the lowest unresolved, not running lane whose predecessors are done."""
    for lane in sorted(deps):
        if lane in results or lane in running_lanes:
            continue
        if all(p in results for p in deps[lane]):
            return lane
    return None


def _collect(done, running, results, error):
    """Consume a whole completion batch. Return the first observed error."""
    for fut in sorted(done, key=lambda f: running[f]):
        lane = running.pop(fut)
        exc = fut.exception()
        if exc is None:
            results[lane] = fut.result()
        elif error is None:
            error = exc
    return error


def run_ready(deps, accepted, worker, cancel, *, capacity=None, slot=None):
    """Run unresolved lanes of a DAG with at most two in flight.

    Returns [results[i] for i in sorted(deps)]. Re-raises the first observed
    worker exception after setting cancel and draining running work. Raises
    RuntimeError on preset or observed cancellation, or on a stalled graph.
    """
    if cancel.is_set():
        raise RuntimeError("cancellation already requested")
    results = dict(accepted)
    running = {}
    error = None
    stopped = False
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT) as pool:
        while True:
            with ExitStack() as stack:
                while len(running) < MAX_CONCURRENT:
                    lane = _next_ready(deps, results, set(running.values()))
                    if lane is None:
                        break
                    if cancel.is_set():
                        stopped = True
                        break
                    # Only gate a second submission. Existing workers always drain.
                    if running and capacity is not None and capacity() == 1:
                        break
                    if running and slot and not stack.enter_context(slot()):
                        break
                    if cancel.is_set():
                        stopped = True
                        break
                    inputs = {p: results[p] for p in deps[lane]}
                    running[pool.submit(worker, lane, inputs)] = lane
                if stopped or not running:
                    break
                done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            error = _collect(done, running, results, error)
            if error is not None:
                cancel.set()
                stopped = True
                break
            if cancel.is_set():
                stopped = True
                break
        while running:
            done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            error = _collect(done, running, results, error)
    if error is not None:
        cancel.set()
        assert cancel.is_set()
        raise error
    if stopped:
        raise RuntimeError("cancelled")
    if cancel.is_set():
        raise RuntimeError("cancelled")
    if any(lane not in results for lane in deps):
        raise RuntimeError("stalled graph: unresolved lanes with no ready work")
    if cancel.is_set():
        raise RuntimeError("cancelled")
    return [results[i] for i in sorted(deps)]
