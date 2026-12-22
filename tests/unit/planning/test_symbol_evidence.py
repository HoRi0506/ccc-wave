"""Graph evidence stays bounded, scoped and separate from the legacy preview."""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

if importlib.util.find_spec('symbol_preview') is None:
    for parent in Path(__file__).resolve().parents:
        if (parent / 'wave').is_dir():
            sys.path.extend(sorted({str(p.parent) for p in (parent / 'wave').rglob('*.py')}))
            break

import symbol_evidence
import symbol_preview

REJECTED = (Exception, SystemExit)
GRAPH_KEYS = {'dispatchable', 'symbol', 'origin', 'references', 'evidence_limited'}
LEGACY_KEYS = {'state', 'required', 'semantic', 'additional', 'review_before_omitting',
               'limited', 'source_sha256', 'engine', 'lexical_engine', 'reason', 'model_calls'}


def hit(uri, line=0, character=0):
    return {'uri': uri, 'range': {'start': {'line': line, 'character': character}}}


def ref(path, line, column):
    return {'path': path, 'line': line, 'column': column}


class EvidenceTest(unittest.TestCase):
    def test_word_covers_cursor_at_start_middle_and_end(self):
        for offset in (4, 7, 10):
            self.assertEqual(symbol_evidence.word_at('x = run_it(1)', offset if offset < 10 else 9),
                             'run_it')

    def test_word_boundaries(self):
        self.assertEqual(symbol_evidence.word_at('a' * 256, 100), 'a' * 256)
        with self.assertRaisesRegex(REJECTED, 'symbol exceeds'):
            symbol_evidence.word_at('a' * 257, 100)
        with self.assertRaisesRegex(REJECTED, 'select a symbol'):
            symbol_evidence.word_at('a + b', 2)

    def test_sorts_deduplicates_and_scopes(self):
        hits = [hit('a.py', 1, 2), hit('b.py', 10, 0), hit('b.py', 2, 9), hit('b.py', 2, 3),
                hit('b.py', 2, 3), hit('target.py'), hit('outside.py')]
        self.assertEqual(symbol_evidence.references(hits, ['b.py', 'a.py']), (
            [ref('b.py', 3, 4), ref('b.py', 3, 10), ref('b.py', 11, 1), ref('a.py', 2, 3)],
            False))

    def test_malformed_hits_are_skipped_and_flagged(self):
        bad = [None, 'a.py', {}, {'uri': 'outside.py'}, {'uri': 'a.py', 'range': []},
               {'uri': 'a.py', 'range': {'start': None}}, hit(None), hit(''), hit(['a.py']),
               hit('a.py', -1), hit('a.py', 0, -1), hit('a.py', True), hit('a.py', 1.0),
               hit('a.py', '1'), hit('a.py', 2**31), hit('a.py', 0, 2**31),
               hit('outside.py', -1)]
        for value in bad:
            with self.subTest(value=value):
                self.assertEqual(symbol_evidence.references([value, hit('a.py')], ['a.py']),
                                 ([ref('a.py', 1, 1)], True))

    def test_largest_position_and_empty_input(self):
        top = 2**31 - 1
        self.assertEqual(symbol_evidence.references([hit('a.py', top, top)], ['a.py']),
                         ([ref('a.py', 2**31, 2**31)], False))
        self.assertEqual(symbol_evidence.references([], ['a.py']), ([], False))

    def test_cap_is_applied_to_inspected_hits(self):
        outside = [hit('outside.py')] * 99
        self.assertEqual(symbol_evidence.references([*outside, hit('a.py')], ['a.py']),
                         ([ref('a.py', 1, 1)], False))
        self.assertEqual(symbol_evidence.references(
            [*outside, hit('outside.py'), hit('a.py')], ['a.py']), ([], True))


class CommandTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for name in ('target.py', 'a.py', 'b.py'):
            (self.root / name).write_text('x = run_it(1)\n', encoding='utf-8')

    def preview(self, hits, graph=True, lexical=(), limited=False, engine='lsp',
                candidates=('b.py', 'a.py'), row='x = run_it(1)', during=None):
        matches = [{'path': name} for name in lexical]
        answer = {'engine': engine, 'result': hits}
        if engine != 'lsp':
            answer.update(result=matches, limited=limited, reason='no server')

        def query(*_args, **_kwargs):
            if during:
                during()
            return answer

        language = symbol_preview.language
        args = [str(self.root), 'target.py', '1', '7', '--', *candidates]
        with mock.patch.object(symbol_preview, 'active'), \
                mock.patch.object(symbol_preview, 'allowed') as scope, \
                mock.patch.object(language, 'position', return_value=(row, 6)), \
                mock.patch.object(language, 'environment', return_value={}), \
                mock.patch.object(language, 'query', side_effect=query), \
                mock.patch.object(language, 'fallback',
                                  return_value=('text', matches, limited)):
            result = symbol_preview.command(['--graph', *args] if graph else args)
        scope.assert_called_once()
        return result

    def test_graph_only_adds_fields_to_legacy_result(self):
        hits = [hit('a.py', 0, 4), hit('b.py', 0, 4)]
        legacy = self.preview(hits, graph=False, lexical=['a.py'])
        graph = self.preview(hits, lexical=['a.py'])
        self.assertEqual(set(legacy), LEGACY_KEYS)
        self.assertEqual(list(legacy['semantic']), ['b.py', 'a.py'])
        self.assertEqual((legacy['state'], legacy['required'], legacy['engine'],
                          legacy['lexical_engine'], legacy['limited'], legacy['model_calls']),
                         ('advisory', ['target.py'], 'lsp', 'text', False, 0))
        self.assertEqual({key: graph[key] for key in LEGACY_KEYS}, legacy)
        self.assertEqual({key: graph[key] for key in set(graph) - LEGACY_KEYS}, {
            'dispatchable': False, 'symbol': 'run_it', 'origin': ref('target.py', 1, 7),
            'references': [ref('b.py', 1, 5), ref('a.py', 1, 5)], 'evidence_limited': False})

    def test_hit_after_cap_does_not_enter_semantic(self):
        hits = [hit('outside.py')] * 100 + [hit('b.py')]
        graph = self.preview(hits)
        self.assertEqual(list(graph['semantic']), [])
        self.assertEqual(graph['references'], [])
        self.assertIs(graph['evidence_limited'], True)
        self.assertIs(graph['limited'], True)
        legacy = self.preview(hits, graph=False)
        self.assertEqual(list(legacy['semantic']), ['b.py'])
        self.assertFalse(GRAPH_KEYS & set(legacy))

    def test_malformed_outside_hit_is_flagged(self):
        graph = self.preview([{'uri': 'outside.py'}])
        self.assertEqual(graph['references'], [])
        self.assertIs(graph['evidence_limited'], True)
        self.assertIs(graph['limited'], False)

    def test_non_string_uri_is_flagged(self):
        graph = self.preview([hit(['b.py']), hit('b.py')])
        self.assertEqual(graph['references'], [ref('b.py', 1, 1)])
        self.assertIs(graph['evidence_limited'], True)

    def test_lexical_matches_never_become_references(self):
        graph = self.preview([], engine='text', lexical=['a.py'])
        self.assertEqual(graph['references'], [])
        self.assertIs(graph['evidence_limited'], True)
        graph = self.preview([hit('b.py')], lexical=['a.py'])
        self.assertEqual(graph['references'], [ref('b.py', 1, 1)])
        self.assertIs(graph['evidence_limited'], False)

    def test_limited_fallback_limits_evidence(self):
        self.assertIs(self.preview([hit('b.py')], limited=True)['evidence_limited'], True)

    def test_candidate_bounds(self):
        names = ['c%d.py' % index for index in range(12)]
        for name in names:
            (self.root / name).write_text('run_it\n', encoding='utf-8')
        self.assertEqual(self.preview([hit('c10.py')], candidates=names[:11])['references'],
                         [ref('c10.py', 1, 1)])
        for candidates in ([], names):
            with self.assertRaisesRegex(REJECTED, '1 to 11 candidates'):
                self.preview([], candidates=candidates)
        self.assertEqual(set(self.preview([], graph=False, candidates=names)), LEGACY_KEYS)

    def test_long_symbol_is_rejected_only_for_graph(self):
        row = 'a' * 257
        with self.assertRaisesRegex(REJECTED, 'symbol exceeds'):
            self.preview([], row=row)
        self.assertEqual(set(self.preview([], graph=False, row=row)), LEGACY_KEYS)

    def test_source_change_is_rejected(self):
        def change():
            (self.root / 'b.py').write_text('changed\n', encoding='utf-8')
        with self.assertRaisesRegex(REJECTED, 'source changed'):
            self.preview([], during=change)


if __name__ == '__main__':
    unittest.main()
