"""Replay calls and queue outcomes against an earlier portable installation."""
from collections import Counter
from concurrent.futures import Future
from contextlib import nullcontext
from importlib.util import module_from_spec, spec_from_file_location
from itertools import islice, product
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
import json
import sys


def load(root, name):
    spec = spec_from_file_location('test_' + name, root / (name + '.py'))
    obj = module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def outcome(fn, *args):
    try:
        value = fn(*args)
        return type(value), value
    except Exception as exc:
        return type(exc), str(exc)


def replay(module, provider, scenario):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        calls = []
        cancel = Event()
        marker = folder / 'STOP'
        if scenario == 'cancel':
            cancel.set()
        if scenario == 'stop':
            marker.touch()

        def dispatch(*args):
            calls.append(args[3]['provider'])
            if scenario == 'late_cancel':
                cancel.set()
            if scenario == 'late_stop':
                marker.touch()
            if scenario == 'exit':
                raise ValueError('CLI exit or stream failure')
            return 'test-session', [] if scenario == 'malformed' else {'ok': True}

        def saved(path, value):
            calls.append(path.name if path.parent == folder else 'session')

        stubs = dict(cgo_peer=SimpleNamespace(invoke=None),
                     repair_session=SimpleNamespace(dispatch=dispatch),
                     pulse=SimpleNamespace(measure=lambda *args: nullcontext()),
                     child_watch=SimpleNamespace(tracking=lambda *args: nullcontext()),
                     answer_format=SimpleNamespace(worker_answers=lambda *args: nullcontext()),
                     prompt_bytes=SimpleNamespace(prompt_bytes=lambda *a, **kw: b'input'))
        obj = SimpleNamespace(cancel=cancel, folder=folder, sessions=folder/'sessions',
                              assignment=None, event=lambda *a: 1, repair_answers=False,
                              turn=lambda *a: 0, reason=None)
        role = dict(provider=provider, model='test', effort='high')
        with patch.dict(sys.modules, stubs), patch.object(module, 'save', saved):
            result = outcome(module.Peers.call, obj, 'work', 1, role, 'test', {})
        assert calls.count(provider) == int(scenario not in ('cancel', 'stop'))
        assert (folder/'.call-1-saved').exists() == (scenario == 'ok')
        return result, calls, obj.reason


def batch(module, prior, left, right):
    running, results = {}, {}
    for lane, failed in ((2, right), (1, left)):
        future = Future()
        if failed:
            future.set_exception(ValueError(str(lane)))
        else:
            future.set_result(lane)
        running[future] = lane
    error = module._collect(set(running), running, results, ValueError('prior') if prior else None)
    return str(error), results, len(running)


def run(module, scenario):
    calls, cancel = [], Event()
    if scenario == 'preset':
        cancel.set()

    def worker(lane, inputs):
        calls.append(lane)
        if scenario in ('cancel', 'both'):
            cancel.set()
        if scenario in ('error', 'both'):
            raise ValueError('worker')
        return lane

    deps = {1: (), 2: (1,), 3: (2,)}
    if scenario == 'stall':
        deps[1] = (3,)
    accepted = {1: 1} if scenario == 'accepted' else {}
    result = outcome(module.run_ready, deps, accepted, worker, cancel)
    assert not set(accepted).intersection(calls) and len(calls) == len(set(calls))
    return result, calls, cancel.is_set()


def cases(module, name):
    values = (-1, 0, 1, 2, 3, 7, 8, 9, 255, 256, True, None)
    flags = (False, True, 0, None)
    if name == 'dispatch_route':
        for args in product(values, values, flags):
            yield outcome(module.next_command, *args)
    if name == 'queue_policy':
        for args in product(values, values, values, flags):
            yield outcome(module.decision, *args)
    if name == 'ready_queue':
        for args in product((False, True), repeat=3):
            yield batch(module, *args)
        for mode in ('preset', 'ok', 'accepted', 'error', 'cancel', 'both', 'stall'):
            yield run(module, mode)
    if name == 'peers':
        modes = ('ok', 'cancel', 'stop', 'late_cancel', 'late_stop', 'exit', 'malformed')
        for args in product(('codex', 'claude'), modes):
            yield replay(module, *args)
    if name == 'failure_signal':
        for text in ('MODEL_NOT_FOUND', 'model not found', 'model is not supported',
                     'token_expired', 'authentication_error', 'please log in',
                     'refresh_token_reused', 'token_expired model_not_found', 'ok'):
            yield outcome(module.classify, text)
            for kind in ('error', 'turn.failed', 'result'):
                for error in (False, True):
                    raw = json.dumps(dict(type=kind, is_error=error, text=text)).encode()
                    yield outcome(module.check, b'bad json\n' + raw)


def oracle(key, args):
    if key == 'ccc_route':
        rev, lanes, bench = args
        return 2 if rev == 1 and lanes >= 2 and not bench else 1
    if key == 'ccc_admit':
        rank, active, cap, stop = args
        return 0 if stop else 2 if rank == 0 and active < cap else 1
    if key == 'ccc_collect':
        return 1 if not args[0] else 0 if args[1] else 2
    if key == 'ccc_collect_actions':
        return 37 if args == () else None
    if key == 'ccc_collect_order':
        mask, = args
        lanes = [lane for lane in range(1, 9) if (mask >> (lane - 1)) & 1]
        return sum(lane << (4 * i) for i, lane in enumerate(lanes))
    if key in ('ccc_after', 'ccc_diagnostic'):
        return 2 if args[0] else args[1]
    if key == 'ccc_end':
        return 3 if args[0] else 2 if args[1] else args[2]
    if key == 'ccc_peer':
        cancel, marker, phase, valid = args
        return 0 if cancel or marker else 2 if phase and not valid else 1
    if key == 'ccc_settle':
        done, failed, prior = args
        lanes = [lane for lane in range(1, 9) if (done >> (lane - 1)) & 1]
        if (not 0 < done < 256 or len(lanes) > 2 or (failed | done) != done
                or prior not in (0, 1)):
            return -1
        bad = [lane for lane in lanes if (failed >> (lane - 1)) & 1]
        good = [lane for lane in lanes if lane not in bad]
        value = sum((lane << (4 * i)) + (1 << (lane + 7)) for i, lane in enumerate(good))
        if bad and not prior:
            value += bad[0] << 16
        return value + (0xA00000 if bad or prior else 0x400000)
    if key == 'ccc_queue_cycle':
        return 0xD9C0 if args == () else None
    raise AssertionError(key)


def check_native(raw):
    """Check decisions that the native queue path may no longer reach itself."""
    inputs = [(key, args) for key in ('ccc_collect', 'ccc_after')
              for args in product((0, 1), repeat=2)]
    for low, high in product(range(8), repeat=2):
        if low <= high:
            one, two = 1 << low, 1 << high
            for failed, prior in product({0, one, two, one | two}, (0, 1)):
                inputs.append(('ccc_settle', (one | two, failed, prior)))
    for key, args in inputs:
        result = raw(key, *args)
        assert type(result) is int and result == oracle(key, args), (key, args, result)


def compare(new, old, name, mode):
    import native_metrics
    raw = native_metrics.call
    calls = Counter()
    errors = []

    def traced(key, *args):
        if key in ('ccc_dispatch_rules', 'ccc_settle_next', 'ccc_settle_effects'):  # Keep scalar paths covered.
            return None
        # These decisions have their own dedicated checks.
        if key in ('ccc_ready', 'ccc_ready_pick', 'ccc_dispatch_pair', 'ccc_dispatch_state'):
            return raw(key, *args)
        calls[key] += 1
        if mode == 'exception':
            raise RuntimeError('unavailable')
        if mode != 'native':
            return mode
        result = raw(key, *args)
        try:
            expected = oracle(key, args)
        except Exception as exc:
            # Callers fall back on any exception, so record it instead of raising.
            errors.append((key, args, repr(exc)))
            return result
        if type(result) is not int or result != expected:
            errors.append((key, args, result))
        return result

    before = list(cases(load(old, name), name))
    with patch.object(native_metrics, 'call', traced), patch.dict(sys.modules):
        sys.modules.pop('provider_gate', None)
        stream = cases(load(new, name), name)
        after = list(islice(stream, 8))
        batched = Counter(calls)
        after.extend(stream)
    assert len(before) == len(after)
    for i, (a, b) in enumerate(zip(before, after)):
        assert a == b, (name, mode, i, a, b)
    assert not errors and calls, (name, errors[:3], calls)
    if name == 'ready_queue':
        # Eight two-lane _collect batches, then run() cases with one worker call per completion.
        completed = sum(len(item[1]) for item in after[8:])
        assert completed and calls['ccc_settle'] == completed, (completed, calls)
        assert calls['ccc_end'], calls
        assert calls['ccc_queue_cycle'] == 6, calls  # Once per run() except preset cancellation.
        if mode == 'native':
            # A hidden fallback would still match the baseline, so reject it here.
            assert calls['ccc_collect'] == batched['ccc_collect'], (batched, calls)
            assert not calls['ccc_after'], calls
            check_native(raw)
        else:
            assert all(calls[k] for k in ('ccc_collect', 'ccc_after')), calls
        assert calls['ccc_collect_actions'] == calls['ccc_collect_order'] == 8, calls
    print('PASS', name, mode, len(after), dict(calls))


if __name__ == '__main__':
    current, baseline = map(Path, sys.argv[1:3])
    sys.path[:0] = [str(current), str(current.parent)]
    for scenario in ('native', None, 'exception', -1, 0, 1, 2, 3, True, 255):
        compare(current, baseline, sys.argv[3], scenario)
