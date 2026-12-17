"""Check one discovery policy against an earlier installed Python implementation."""
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


def load(root, name):
    spec = spec_from_file_location("test_" + name, root / (name + ".py"))
    obj = module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def cases(name, root):
    if name == 'language':
        for part in ('', '.', '..', 'a.py', '.x', 'cmake-build-debug', 'cmake-build',
                     'third_party', 'target', 'build', 'node_modules', '한글.rs', None, 42):
            yield 'allowed', (part,)
        for folder in root.iterdir():
            yield 'files', (folder,)
    if name == 'test_readiness':
        groups = ['native', 'java', 'rust', 'go', 'python']
        files = ['CMakeLists.txt', 'pom.xml', 'build.gradle', 'build.gradle.kts',
                 'Cargo.toml', 'Cargo.lock', 'go.mod']
        for a, b in product(range(32), range(128)):
            yield 'gaps', ([g for i, g in enumerate(groups) if a & (1 << i)],
                           [f for i, f in enumerate(files) if b & (1 << i)])
        for args in ((None, []), ([], [[]]), (['rust'] * 2, ['Cargo.toml'] * 2)):
            yield 'gaps', args
    if name == 'lsp_client':
        base = root / 'one'
        values = [None, 0, True, {}, [], {'uri': (base / '한글.rs').as_uri()},
                  {'uri': (base / 'link.py').as_uri()}, {'targetUri': 'https://invalid/'},
                  {'location': {'uri': (root / 'two').as_uri()}}, {'uri': 'file://host/foo'},
                  {'range': [1, 2]}, {'nested': {'location': None}}]
        values.extend('가' * n for n in (0, 4095, 4096, 4097))
        values.extend(list(range(n)) for n in (99, 100, 101))
        for v, depth in product(values, (-1, 0, 7, 8, 9, 2**64, None, 1.2)):
            yield 'restrict', (v, base, depth)
    if name == 'environment_choice':
        states = ('valid', 'unsafe', 'absent', None, [], 'unknown')
        for a, b, uv in product(states, states, (True, False, 1, None, 'uv')):
            yield 'choose', ({'.venv': a, 'venv': b}, uv)
        for d in ({}, {'.venv': 'unsafe'}, {'.venv': 'valid'}, None):
            yield 'choose', (d, False)
    if name == 'setup_resume':
        flags = (True, False, 0, 1, None, 'yes')
        for args in product(('env', 'node', 'package', 'other', None, []), flags, flags, flags):
            yield 'decide', args


def evaluate(module, key, args):
    try:
        response = getattr(module, key)(*args)
        if key == 'files':
            response = list(response)
        return type(response), response
    except Exception as exc:
        return type(exc), str(exc)


def compare(current, baseline, name, root, mode):
    import native_metrics
    raw = native_metrics.call
    symbol = dict(language='ccc_file', test_readiness='ccc_gaps', lsp_client='ccc_lsp',
                  environment_choice='ccc_env', setup_resume='ccc_resume')[name]
    calls = []
    failures = []

    def tracked(key, *args):
        assert key == symbol, key
        calls.append(key)
        if mode == 'fallback':
            return None
        if mode == 'invalid':
            return 999999
        if mode == 'error':
            raise RuntimeError('bridge unavailable')
        answer = raw(key, *args)
        if type(answer) is not int or answer == -1:
            failures.append((key, args, answer))
        return answer

    before = load(baseline, name)
    with patch.object(native_metrics, 'call', tracked):
        after = load(current, name)
        for count, (key, args) in enumerate(cases(name, root), 1):
            expected = evaluate(before, key, args)
            actual = evaluate(after, key, args)
            assert expected == actual, (key, count, expected, actual)
            if key == 'files':
                assert [p.name for p in actual[1]] == ['a.py', 'b.cpp', 'c.java', '한글.rs']
    assert not failures, failures[:3]
    assert calls, (name, mode)
    print('PASS', name, mode, count, 'calls', len(calls))


def main(current, baseline, name):
    sys.path.insert(0, str(current))
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for base in (root / 'one', root / 'two'):
            base.mkdir()
            for f in ('a.py', 'b.cpp', 'c.java', '한글.rs', 'unknown.xyz', 'target/x.py',
                      'cmake-build-d/x.cpp', '.hidden/x.py', 'node_modules/a.js'):
                (base / f).parent.mkdir(exist_ok=True)
                (base / f).touch()
        (root / 'one/link.py').symlink_to(root / 'two/a.py')
        (root / 'two/link').symlink_to(root / 'one')
        for mode in ('native', 'fallback', 'error', 'invalid'):
            compare(current, baseline, name, root, mode)


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
