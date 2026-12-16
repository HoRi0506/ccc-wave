"""The public frame contains only assigned worker IDs supported by the viewer."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent_skills import bind, catalog
from pulse import wire
from skill_labels import labels


class AssignedSkills(unittest.TestCase):
    def test_priority_and_explicit_choice(self):
        task = dict(kind='tests', skills='auto', files=['a.rs', 'b.rs'], context=['doc.md'])
        for mode, expected in [('auto', ['test-design', 'verification-evidence', 'lsp-navigation']),
                               (['repo-map'], ['repo-map'])]:
            node, prompt = {}, {'question': 'Check references'}
            bind(dict(task, skills=mode), node, prompt)
            self.assertEqual(node['skills'], expected)
            for name in expected:
                self.assertIn(f'[{name}]', prompt['question'])
        node = {}
        bind(dict(task, kind='implement'), node, {'question':'Build'})
        self.assertEqual(node['skills'], ['implementation', 'lsp-navigation', 'repo-map'])

    def test_labels_preserve_lane_indices(self):
        rows = [['repo-map'], ['other'], ['repo-map']*2, 'text', [None],
                ['implementation','verification-evidence','repo-map','test-design']]
        result = labels([dict(skills=s) for s in rows], catalog())
        rows[0].clear()
        self.assertEqual(result, [['repo-map'], [], [], [], [], []])

    @patch.dict("sys.modules", cgo_live=SimpleNamespace(MAX_BYTES=8192))
    def test_transient_projection(self):
        original = dict(skills=[['repo-map'], []])
        for level, supported, size, show in [(6,True,8192,True),(6,False,0,False),
                                              (5,True,0,False),(6,True,8193,False)]:
            live = SimpleNamespace(data={'pulse':original}, supports_pulse=level,
                                   supports_skills=supported, _encode=lambda: bytes(size))
            with wire(live):
                self.assertEqual('skills' in live.data['pulse'], show)
            self.assertIs(live.data['pulse'], original)
            self.assertIn('skills', original)
