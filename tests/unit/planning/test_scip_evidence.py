"""SCIP evidence tests with isolated scope and snapshot collaborators."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

_ROOT = Path(__file__).resolve().parents[3]


def _load(relative, modules):
    spec = importlib.util.spec_from_file_location('_scip_test_subject', _ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class ScipEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / 'a.py').write_text('foo()\nfoo()\n', encoding='utf-8')
        (self.root / 'b.py').write_text('foo()\n', encoding='utf-8')
        self.scope = Mock()
        self.snap = Mock(side_effect=self._snapshot)
        self.scip = _load('wave/planning/code_graph/scip_evidence.py', {
            'session_scope': SimpleNamespace(active=lambda: 'session', allowed=self.scope),
            'symbol_preview': SimpleNamespace(snapshot=self.snap),
        })
        self.args = [str(self.root), 'a.py', '1', '1', '--', 'b.py']

    def _snapshot(self, root, names):
        return {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                for name in names}

    def _export(self):
        documents = []
        for name in ('b.py', 'a.py'):
            occurrences = [dict(symbol='global foo', range=[0, 0, 3])]
            if name == 'a.py':
                occurrences[0]['symbolRoles'] = 1
                occurrences.append(dict(symbol='global foo', range=[1, 0, 3]))
            documents.append(dict(relativePath=name,
                                  text=(self.root / name).read_text(encoding='utf-8'),
                                  positionEncoding='UTF16CodeUnitOffsetFromLineStart',
                                  occurrences=occurrences))
        return dict(documents=documents)

    def _invoke(self, payload=None, args=None, raw=None, tty=False):
        if raw is None:
            raw = json.dumps(self._export() if payload is None else payload,
                             ensure_ascii=False).encode('utf-8')
        self.reader = Mock(wraps=io.BytesIO(raw))
        stream = SimpleNamespace(buffer=self.reader, isatty=lambda: tty)
        with patch.object(sys, 'stdin', stream):
            return self.scip.command(self.args if args is None else args)

    def test_normal_sorted_bounded_output_and_repeated_snapshot(self):
        result = self._invoke()
        self.assertEqual(result, dict(
            state='advisory', engine='scip', dispatchable=False, model_calls=0,
            source_sha256=self._snapshot(self.root, ['a.py', 'b.py']),
            references=[dict(path='a.py', line=2, column=1),
                        dict(path='b.py', line=1, column=1)], limited=False))
        self.scope.assert_called_once_with(self.root, 'session')
        self.assertEqual(self.snap.call_count, 2)
        for call in self.snap.call_args_list:
            self.assertEqual(call.args, (self.root, ['a.py', 'b.py']))
        self.reader.read.assert_called_once_with(1048577)

    def test_local_symbols_do_not_cross_documents(self):
        payload = self._export()
        for document in payload['documents']:
            for occurrence in document['occurrences']:
                occurrence['symbol'] = 'local 1'
        self.assertEqual(self._invoke(payload)['references'],
                         [dict(path='a.py', line=2, column=1)])

    def test_utf16_crlf_and_snake_case(self):
        text = '\U0001f600foo()\r\n\U0001f600foo()\r\n'
        (self.root / 'a.py').write_bytes(text.encode('utf-8'))
        document = dict(relative_path='a.py', text=text, position_encoding=2,
                        occurrences=[dict(symbol='x', symbol_roles=1, range=[0, 2, 5]),
                                     dict(symbol='x', range=[1, 2, 5])])
        args = [str(self.root), 'a.py', '1', '3', '--']
        self.assertEqual(self._invoke(dict(documents=[document]), args)['references'],
                         [dict(path='a.py', line=2, column=3)])
        for span in ([0, 1, 5], [0, 0, 1], [0, 2, 8]):
            with self.subTest(span=span), self.assertRaises(ValueError):
                document['occurrences'][0]['range'] = span
                self._invoke(dict(documents=[document]), args)
        document['occurrences'][0]['range'] = [0, 2, 5]
        args[3] = '2'
        with self.assertRaises(ValueError):
            self._invoke(dict(documents=[document]), args)

    def test_invalid_ranges_and_occurrence_fields(self):
        spans = ([], [0, 0, 0], [0, -1, 3], [0, 0, 99], [99, 0, 3],
                 [True, 0, 3], [0, 0.0, 3], [0, 0, 1, 3], '0,0,3')
        changes = [('range', span) for span in spans]
        changes += [('symbolRoles', value) for value in (True, -1, 1.5)]
        changes += [('symbol', value) for value in ('', None, 1)]
        for key, value in changes:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                payload = self._export()
                payload['documents'][1]['occurrences'][0][key] = value
                self._invoke(payload)

    def test_document_scope_text_encoding_and_aliases(self):
        changes = [('relativePath', 'unknown.py'), ('text', 'stale'),
                   ('positionEncoding', 1), ('positionEncoding', True),
                   ('positionEncoding', 'UTF8'), ('relative_path', 'a.py'),
                   ('position_encoding', 2), ('occurrences', None)]
        for key, value in changes:
            with self.subTest(key=key), self.assertRaises(ValueError):
                payload = self._export()
                payload['documents'][1][key] = value
                self._invoke(payload)
        for documents in ([self._export()['documents'][0]] * 2, []):
            with self.subTest(documents=documents), self.assertRaises(ValueError):
                self._invoke(dict(documents=documents))
        payload = self._export()
        payload['documents'][1]['occurrences'][0]['symbol_roles'] = 1
        with self.assertRaises(ValueError):
            self._invoke(payload)

    def test_cursor_requires_one_definition_and_valid_position(self):
        for mode in ('missing', 'ambiguous'):
            payload = self._export()
            occurrences = payload['documents'][1]['occurrences']
            if mode == 'missing':
                occurrences[0].pop('symbolRoles')
            else:
                occurrences.append(occurrences[0].copy())
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self._invoke(payload)
        for line, column in (('0', '1'), ('1', '0'), ('-1', '1'), ('1', '4'),
                             ('99', '1'), ('1', '999'), ('one', '1')):
            with self.subTest(line=line, column=column), self.assertRaises(ValueError):
                self._invoke(args=[str(self.root), 'a.py', line, column, '--', 'b.py'])

    def test_stale_second_snapshot(self):
        hashes = self._snapshot(self.root, ['a.py', 'b.py'])
        self.snap.side_effect = [hashes, dict(hashes, **{'a.py': '0' * 64})]
        with self.assertRaises(ValueError):
            self._invoke()
        self.assertEqual(self.snap.call_count, 2)

    def test_strict_json_and_safe_errors(self):
        valid = json.dumps(self._export())[:-1]
        invalid = [b'\xff', b'{secret', b'[]',
                   (valid + ',"ignored":0,"ignored":1}').encode(),
                   (valid + ',"ignored":{"x":1,"x":2}}').encode(),
                   (valid + ',"ignored":NaN}').encode(),
                   (valid + ',"ignored":Infinity}').encode(),
                   (valid + ',"ignored":1e9999}').encode(),
                   (valid + ',"ignored":' + '[' * 1500 + '0'
                    + ']' * 1500 + '}').encode()]
        for raw in invalid:
            with self.subTest(raw_length=len(raw)):
                with self.assertRaisesRegex(ValueError, '^invalid SCIP evidence$'):
                    self._invoke(raw=raw)

    def test_deterministic_nesting_limit_and_string_escapes(self):
        prefix = json.dumps(self._export())[:-1] + ',"ignored":'
        for depth in (62, 63):
            raw = (prefix + '[' * depth + '0' + ']' * depth + '}').encode()
            self.assertEqual(self._invoke(raw=raw)['engine'], 'scip')
        raw = (prefix + '[' * 64 + '0' + ']' * 64 + '}').encode()
        with self.assertRaisesRegex(ValueError, '^invalid SCIP evidence$'):
            self._invoke(raw=raw)
        payload = self._export()
        payload['ignored'] = '[]{}' * 80 + chr(34) + chr(92)
        self.assertEqual(self._invoke(payload)['engine'], 'scip')
        with patch.object(self.scip.json, 'loads', side_effect=RecursionError):
            with self.assertRaisesRegex(ValueError, '^invalid SCIP evidence$'):
                self._invoke()

    def test_noninteractive_and_byte_limit(self):
        with self.assertRaises(ValueError):
            self._invoke(tty=True)
        self.reader.read.assert_not_called()
        with self.assertRaises(ValueError):
            self._invoke(raw=b' ' * 1048577)
        self.reader.read.assert_called_once_with(1048577)

    def test_root_and_name_limits(self):
        for root in ('/', str(Path.home().resolve()), '.', str(self.root / 'missing')):
            with self.subTest(root=root), self.assertRaises(ValueError):
                self._invoke(args=[root, 'a.py', '1', '1', '--'])
        for candidates in (['a.py'], ['b%d.py' % index for index in range(12)]):
            with self.subTest(candidates=candidates), self.assertRaises(ValueError):
                self._invoke(args=[str(self.root), 'a.py', '1', '1', '--'] + candidates)
        self.snap.assert_not_called()

    def test_occurrence_limit_deduplication_and_reference_cap(self):
        args = [str(self.root), 'a.py', '1', '1', '--']
        document = self._export()['documents'][1]
        document['occurrences'] = [document['occurrences'][0]] + [
            document['occurrences'][1]] * 4095
        self.assertEqual(len(self._invoke(dict(documents=[document]), args)['references']), 1)
        document['occurrences'].append(document['occurrences'][-1])
        with self.assertRaises(ValueError):
            self._invoke(dict(documents=[document]), args)
        document['text'] = 'foo\n' * 102
        (self.root / 'a.py').write_text(document['text'], encoding='utf-8')
        document['occurrences'] = [dict(symbol='x', symbolRoles=1, range=[0, 0, 3])]
        document['occurrences'] += [dict(symbol='x', range=[line, 0, 3])
                                    for line in range(1, 102)]
        result = self._invoke(dict(documents=[document]), args)
        self.assertTrue(result['limited'])
        self.assertEqual(len(result['references']), 100)
        self.assertEqual(result['references'][-1], dict(path='a.py', line=101, column=1))

    def test_context_dispatch_and_legacy_arguments(self):
        context = _load('wave/planning/context_preview.py', {
            'context_reach': SimpleNamespace(select=Mock()),
            'language': SimpleNamespace(allowed=Mock()),
            'plan': SimpleNamespace(require=Mock()),
            'python_edges': SimpleNamespace(imports=Mock()),
            'session_scope': SimpleNamespace(active=Mock(), allowed=Mock()),
        })
        delegated = Mock(return_value={'engine': 'scip'})
        with patch.dict(sys.modules, {'scip_evidence': SimpleNamespace(command=delegated)}):
            self.assertEqual(context.command(['--scip'] + self.args), {'engine': 'scip'})
        delegated.assert_called_once_with(self.args)
        with patch.object(context, 'preview', return_value={'state': 'advisory'}) as legacy:
            self.assertEqual(context.command([str(self.root), 'a.py', '--', 'b.py']),
                             {'state': 'advisory'})
        legacy.assert_called_once_with(str(self.root), ['a.py'], ['b.py'])
