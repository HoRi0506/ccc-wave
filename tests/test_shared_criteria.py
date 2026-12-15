"""Plan-only projection must preserve all completion criteria and legacy inputs."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'wave'))
from prompt_bytes import prompt_bytes
from role_refs import shared_completion


class SharedCriteriaTests(unittest.TestCase):
    def test_mixed_round_trip(self):
        a, b = '가' * 120, 'b' * 120
        original = dict(nodes=[dict(id=str(i), done=value)
                               for i, value in enumerate([a, b, a, 'unique', b])])
        data = dict(assignment=dict(context=original), plan={}, plan_digest='p')
        before = copy.deepcopy(data)
        raw = prompt_bytes('review', data)
        self.assertEqual(data, before)
        self.assertLess(raw.index(b'done_definitions'), raw.index(b'"nodes"'))
        decoded = json.loads(raw)['input']
        context = decoded['assignment']['context']
        definitions = context.pop('done_definitions')
        self.assertEqual(definitions, {'D1': a, 'D2': b})
        for node in context['nodes']:
            if 'done_ref' in node:
                node['done'] = definitions[node.pop('done_ref')]
        self.assertEqual(decoded, before)
        del data['plan']
        self.assertNotIn(b'done_definitions', prompt_bytes('work', data))

    def test_mixed_identity_fallback(self):
        common = 'x' * 120
        for last in [dict(done='different', done_ref='D1'), dict(done=None),
                     dict(done=' '), {}, None]:
            ctx = dict(nodes=[dict(done=common), dict(done=common), last])
            self.assertIs(shared_completion(ctx), ctx)
        for extra in [dict(done_definitions={}), dict(done_for_all_nodes='existing')]:
            ctx = dict(nodes=[dict(done=value) for value in [common, common, 'y']], **extra)
            self.assertIs(shared_completion(ctx), ctx)
        short = dict(nodes=[dict(done=v) for v in ['a', 'a', 'b']])
        self.assertIs(shared_completion(short), short)

    def test_homogeneous_keeps_legacy_fields(self):
        common = 'x' * 120
        ctx = dict(done_definitions=0, nodes=[dict(done=common, done_ref='D1'), dict(done=common)])
        self.assertEqual(shared_completion(ctx), dict(
            done_for_all_nodes=common, done_definitions=0, nodes=[dict(done_ref='D1'), {}]))
