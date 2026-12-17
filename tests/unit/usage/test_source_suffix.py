import copy
import json
import unittest

from prompt_bytes import prompt_bytes
from source_suffix import compact_suffixes


class SourceSuffixTest(unittest.TestCase):
    def setUp(self):
        text = '본문\n' * 1400
        self.body = dict(task=dict(files=['a.py']),
                         sources={'a.py': text+'target', 'b.py': text, 'c.py': text+'end',
                                  'd.py': text+'end\nnext'})

    def test_round_trip_preserves_targets_and_avoids_reference_chains(self):
        original = copy.deepcopy(self.body)
        packet = prompt_bytes('contract', self.body, worker_provider='codex')
        self.assertLess(len(packet), len(prompt_bytes('contract', self.body)))
        data = json.loads(packet)['input']
        self.assertEqual(set(data['sources']), {'a.py', 'b.py'})
        rebuilt = data['sources'].copy()
        for name, ref in data['source_append'].items():
            rebuilt[name] = data['sources'][ref['base']] + ref['suffix']
        self.assertEqual(rebuilt, original['sources'])
        self.assertEqual(self.body, original)

    def test_fallback_paths(self):
        for key in ('source_copy_of','source_append','tasks','previous','candidate'):
            body = dict(self.body, **{key: {}})
            self.assertIs(compact_suffixes(body), body)
        for files in ([], ['missing'], ['b.py','b.py']):
            body = dict(self.body, task=dict(files=files))
            self.assertIs(compact_suffixes(body), body)
        for provider in ('claude', None):
            result = json.loads(prompt_bytes('work', self.body, worker_provider=provider))
            self.assertEqual(result['input'], self.body)

    def test_no_substring_or_short_prefix(self):
        for text in ('a', 'a'*4500):
            body = dict(task=dict(files=['z']), sources={'z':'w', 'b':text,
                        'c':('x' if len(text)>1 else '')+text+'end'})
            self.assertIs(compact_suffixes(body), body)
