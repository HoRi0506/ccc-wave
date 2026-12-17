"""Compare recovery decisions and isolated filesystem effects across two installations."""
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


def load(root, name):
    spec = spec_from_file_location("test_" + name, root / (name + ".py"))
    obj = module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def cases(name):
    if name == 'approved_attempt':
        events = [['work', 0, 'verified'], ['review', 0, 'verified'], ['review', 0, 'revise'],
                  ['work', 1, 'verified'], ['review', 1, 'verified'], ['work', 0, 'failed'],
                  ['work', False, 'verified'], ['unknown', 1, 'verified']]
        for n in range(5):
            for rows in product(events, repeat=n):
                yield 'approved_turn', (list(rows),)
        for rows in (None, {}, [[]], [events[0], events[1], events[7]], events):
            yield 'approved_turn', (rows,)
    if name == 'multi_reuse':
        for edges, roles in product(product((0, 1), repeat=6), product(range(3), repeat=3)):
            links = iter(edges)
            graph = {i: tuple(j for j in range(1, 4) if i != j and next(links))
                     for i in range(1, 4)}
            ok, bad = [{i+1 for i, r in enumerate(roles) if r == v} for v in (1, 2)]
            yield 'reusable', (graph, ok, bad)
        for n in range(2, 10):
            graph = {i: (i-1,) if i > 1 else () for i in range(1, n+1)}
            for ok in (set(range(1, n)), {True}, {0}, [1], {1}, {n}):
                yield 'reusable', (graph, ok, {n})
    if name == 'recovery_policy':
        values = (-1, 0, 1, 2, 7, 8, 9, True, None, 2**80)
        for args in product(('go', 'ready', None, []), values, values, values):
            yield 'retryable', args
        for args in product(('recoverable', 'done', None, []), (True, False, 0, None)):
            yield 'removable', args
    if name == 'recovery_choice':
        for n in range(10):
            for states in product(('done', 'interrupted'), repeat=n):
                yield 'choose', (list(states),)
        for states in (['running'], ['failed', 'interrupted'], [None], None, ('done',)):
            yield 'choose', (states,)
    if name == 'apply_verified':
        for mode, bench, ext, stop in product(('code', 'research', None), (0, 1), (0, 1),
                                               ('', 'STOP', 'combined.json', 'interrupted.json')):
            yield 'scope', (mode, bench, ext, stop)
    if name == 'apply_files':
        for action in ('ok', 'fail', 'interrupt', 'edit', 'new', 'collision'):
            yield 'publish', (action,)


def scope(obj, mode, bench, extension, marker):
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        run = root / 'run'
        run.mkdir()
        project = root / 'project'
        project.mkdir()
        if marker:
            (run / marker).touch()
        plan = {'mode': mode}
        if bench:
            plan['workbench'] = False
        return obj._scope(run, {'extension': None} if extension else {}, plan, project)


def publish(obj, action):
    with TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        run, root = base / 'run', base / 'root'
        run.mkdir(mode=0o700)
        root.mkdir()
        src, new = root / 'a.py', root / 'pkg/z.py'
        src.write_bytes(b'before')
        if action == 'collision':
            new.parent.mkdir()
            new.write_bytes(b'other')
        calls = []

        def check():
            calls.append(True)
            if action == 'interrupt':
                raise KeyboardInterrupt()
            if action in ('edit', 'new'):
                (src if action == 'edit' else new).write_bytes(b'other')
            return action == 'ok'

        try:
            outcome = obj.commit(run, root, {'a.py': 'before', 'pkg/z.py': ''},
                                 {'a.py': 'after', 'pkg/z.py': 'new'}, {'pkg/z.py'}, check)
            result = outcome['state']
        except ValueError as exc:
            result = str(exc)
        files = {str(p.relative_to(root)): p.read_bytes() if p.is_file() else None
                 for p in root.rglob('*')}
        evidence = json.loads((run / 'apply/outcome.json').read_text())
        if "backup" in evidence:
            assert Path(evidence["backup"]) == run / "apply"
            evidence["backup"] = "apply"
        return result, files, evidence, len(calls)


def evaluate(module, key, args):
    if key == 'publish':
        return publish(module, *args)
    try:
        value = scope(module, *args) if key == 'scope' else getattr(module, key)(*args)
        return type(value), value
    except Exception as exc:
        return type(exc), str(exc)


def reference(key, args):
    if key == 'ccc_turn':
        return {(1, 2, 0, 0): 1, (1, 3, 4, 5): 2, (6, 4, 5, 0): 2}.get(args, 0)
    if key == 'ccc_reuse':
        _, ok, bad, deps = args
        return ok if ok and bad and not ok & bad and not deps & ~ok else 0
    if key == 'ccc_retryable':
        go, revision, carried, total = args
        return int(go and revision == 1 and 1 <= carried < total <= 8)
    if key == 'ccc_remove':
        return int(args == (1, 0))
    if key == 'ccc_interrupt':
        _, mask = args
        return mask.bit_length() if bin(mask).count('1') == 1 else 0
    if key == 'ccc_apply':
        return int(args == (1, 0, 0))
    if key == 'ccc_rollback':
        return 1 if not args[0] else 2 * args[1]
    raise AssertionError(key)


def compare(new, old, name, mode):
    import native_metrics
    original = native_metrics.call
    seen = Counter()
    errors = []

    def tracked(key, *args):
        seen[key] += 1
        if mode == 'exception':
            raise RuntimeError('unavailable')
        if mode != 'native':
            return mode
        answer = original(key, *args)
        if type(answer) is not int or answer != reference(key, args):
            errors.append((key, args, answer))
        return answer

    before = load(old, name)
    with patch.object(native_metrics, 'call', tracked):
        after = load(new, name)
        for i, (key, args) in enumerate(cases(name), 1):
            expected = evaluate(before, key, args)
            actual = evaluate(after, key, args)
            assert expected == actual, (key, i, args, expected, actual)
            if key == 'scope' and args == ('code', 0, 0, ''):
                assert actual == (type(None), None), actual
            if key == 'publish':
                result, files, evidence, count = actual
                assert count == int(args[0] != 'collision')
                if args[0] in ('fail', 'interrupt'):
                    assert files == {'a.py': b'before'} and evidence['state'] == 'failed'
                if args[0] in ('new', 'edit'):
                    assert b'other' in files.values() and evidence['state'] == 'rollback_conflict'
    assert seen and not errors, (name, seen, errors[:3])
    print('PASS', name, mode, i, dict(seen))


if __name__ == '__main__':
    current, baseline = map(Path, sys.argv[1:3])
    sys.path[:0] = [str(current), str(current.parent)]
    module = 'apply_files' if sys.argv[3] == 'rollback_part' else sys.argv[3]
    for scenario in ('native', None, 'exception', -1, 0, 1, 2, 3, True, 255):
        compare(current, baseline, module, scenario)
