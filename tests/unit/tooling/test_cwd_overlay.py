"""Check the peer working-directory overlay without running a provider."""
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools/packaging'))
import cwd_overlay  # noqa: E402

BEFORE = b'    with tempfile.TemporaryDirectory() as cwd:\n'
SIGNATURE = b'def invoke(bundle, role, prompt, cancelled):\n'
HEAD = b'import tempfile\n\n\n' + SIGNATURE + b'    argv = [bundle, role, prompt]\n'
TAIL = b'        return argv, cwd, cancelled\n'
SOURCE = HEAD + BEFORE + TAIL
EMPTY = b'import tempfile\n\n\n' + SIGNATURE + b'    return None\n\n\n'


class Context:
    def __init__(self, path):
        self.path = path
        self.closed = False

    def __enter__(self):
        return self.path

    def __exit__(self, *_):
        self.closed = True
        return False


def patched(source=SOURCE):
    items = {cwd_overlay.KEY: (source, 0o640)}
    cwd_overlay.apply(items)
    return items


def load(fallback):
    """Execute the patched fixture with a dummy temporary directory."""
    namespace = {}
    exec(patched()[cwd_overlay.KEY][0], namespace)
    namespace['tempfile'] = types.SimpleNamespace(TemporaryDirectory=fallback)
    return namespace['invoke']


def unexpected():
    raise AssertionError('fallback must not be used')


class CwdOverlayTest(unittest.TestCase):
    def assert_rejected(self, source):
        items = {cwd_overlay.KEY: (source, 0o600), 'other': (b'x', 0o644)}
        original = dict(items)
        with self.assertRaises(ValueError):
            cwd_overlay.apply(items)
        self.assertEqual(items, original)

    def test_replaces_only_the_boundary_and_keeps_mode(self):
        items = {cwd_overlay.KEY: (SOURCE, 0o640), 'other': (b'x', 0o644)}
        cwd_overlay.apply(items)
        self.assertEqual(items, {
            cwd_overlay.KEY: (HEAD + cwd_overlay.AFTER + TAIL, 0o640),
            'other': (b'x', 0o644)})

    def test_second_application_is_identical(self):
        items = patched()
        first = dict(items)
        cwd_overlay.apply(items)
        self.assertEqual(items, first)

    def test_uses_peer_directory_for_role(self):
        roles = []
        context = Context('peer')
        module = types.ModuleType('peer_cwd')
        module.directory = lambda role: roles.append(role) or context
        with patch.dict(sys.modules, {'peer_cwd': module}):
            result = load(unexpected)('b', 'reviewer', 'p', 'c')
        self.assertEqual(result, (['b', 'reviewer', 'p'], 'peer', 'c'))
        self.assertEqual(roles, ['reviewer'])
        self.assertTrue(context.closed)

    def test_missing_module_uses_temporary_directory(self):
        context = Context('fallback')
        with patch.dict(sys.modules, {'peer_cwd': None}):
            result = load(lambda: context)('b', 'r', 'p', 'c')
        self.assertEqual(result, (['b', 'r', 'p'], 'fallback', 'c'))
        self.assertTrue(context.closed)

    def test_missing_dependency_is_not_hidden(self):
        def lookup(name):
            if name == 'directory':
                raise ModuleNotFoundError('missing dependency', name='dependency')
            raise AttributeError(name)

        module = types.ModuleType('peer_cwd')
        module.__getattr__ = lookup
        with patch.dict(sys.modules, {'peer_cwd': module}):
            with self.assertRaises(ModuleNotFoundError) as caught:
                load(unexpected)('b', 'r', 'p', 'c')
        self.assertEqual(caught.exception.name, 'dependency')

    def test_missing_directory_function_is_not_hidden(self):
        with patch.dict(sys.modules, {'peer_cwd': types.ModuleType('peer_cwd')}):
            with self.assertRaises(ImportError):
                load(unexpected)('b', 'r', 'p', 'c')

    def test_directory_failure_is_not_hidden(self):
        def directory(role):
            raise OSError('unavailable')

        module = types.ModuleType('peer_cwd')
        module.directory = directory
        with patch.dict(sys.modules, {'peer_cwd': module}):
            with self.assertRaises(OSError):
                load(unexpected)('b', 'r', 'p', 'c')

    def test_rejects_missing_key(self):
        items = {}
        with self.assertRaises(ValueError):
            cwd_overlay.apply(items)
        self.assertEqual(items, {})

    def test_rejects_malformed_boundaries(self):
        after = cwd_overlay.AFTER
        done = HEAD + after + TAIL
        block = b'        pass\n'
        cases = {
            'empty': b'',
            'missing': EMPTY,
            'changed line': SOURCE.replace(b' as cwd:', b' as path:'),
            'carriage returns': SOURCE.replace(b'\n', b'\r\n'),
            'duplicate': HEAD + BEFORE + block + BEFORE + TAIL,
            'adjacent duplicate': HEAD + BEFORE + BEFORE + TAIL,
            'duplicate elsewhere': SOURCE + b'def other():\n' + BEFORE + block,
            'duplicate patch': HEAD + after + block + after + TAIL,
            'patch and original': HEAD + after + block + BEFORE + TAIL,
            'partial patch': done.replace(b'            raise\n', b'            pass\n'),
            'partial with original': SOURCE + b'import peer_cwd\n',
            'patch with leftover': done + b'import peer_cwd\n',
            'syntax error': SOURCE + b'def broken(:\n',
            'patched syntax error': done + b'def broken(:\n',
            'renamed function': SOURCE.replace(b'def invoke', b'def call'),
            'changed signature': SOURCE.replace(b', cancelled):', b'):'),
            'two functions': SOURCE + EMPTY,
        }
        for name, source in cases.items():
            with self.subTest(name):
                self.assert_rejected(source)

    def test_rejects_boundary_outside_direct_invoke_body(self):
        block = b'        pass\n'
        wrappers = {
            'with': (EMPTY + b"with open('x'):\n", block),
            'try': (EMPTY + b'try:\n', block + b'finally:\n    pass\n'),
            'for': (EMPTY + b'for item in ():\n', block),
            'while': (EMPTY + b'while False:\n', block),
            'if': (EMPTY + b'if True:\n', block),
            'function': (EMPTY + b'def other(role):\n', block),
            'string in invoke': (HEAD + b'    text = """\n',
                                 b'    """\n    return text\n'),
            'string after invoke': (EMPTY + b'TEXT = """\n', b'"""\n'),
            'nested in invoke': (SIGNATURE + b'  if True:\n', block),
        }
        for name, (head, tail) in wrappers.items():
            for form, boundary in (('original', BEFORE), ('patched', cwd_overlay.AFTER)):
                with self.subTest(name, form=form):
                    source = head + boundary + tail
                    compile(source, name, 'exec')
                    self.assert_rejected(source)


if __name__ == '__main__':
    unittest.main()
