"""Round-trip every candidate without changing canonical review inputs."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'wave'))
from plan import digest
from prompt_bytes import prompt_bytes
from role_refs import compact_roles


def candidate(provider, effort):
    return dict(id='same', provider=provider, effort=effort,
                instructions_sha256='a'*64, version='2', tools=[])


def context(count):
    pairs = [dict(worker=candidate('claude', 'medium'), reviewer=candidate('codex', 'xhigh')),
             dict(worker=candidate('codex', 'high'), reviewer=candidate('claude', 'high'))]
    return dict(nodes=[dict(id=str(i), selected=i%2+1, candidates=pairs)
                       for i in range(count)], reuse={'lanes':[1]}, policy={'fallback':False})


class RoleRefsTests(unittest.TestCase):
    def test_preserves_roles_choices_policy_and_receipt(self):
        for count in range(2, 9):
            original = context(count)
            data = dict(assignment=dict(context=original, instructions='fixed'), plan_digest='p')
            before = digest(data)
            raw = prompt_bytes('review', data)
            self.assertEqual(before, digest(data))
            restored = json.loads(json.dumps(data, sort_keys=True))
            self.assertEqual(raw, prompt_bytes('review', restored))
            projected = json.loads(raw)['input']
            ctx = projected['assignment']['context']
            definitions = ctx.pop('role_definitions')
            self.assertEqual(len(definitions), 4)
            self.assertLess(raw.index(b'role_definitions'), raw.index(b'"nodes"'))
            for node in ctx['nodes']:
                for pair in node['candidates']:
                    for key, ref in pair.items():
                        pair[key] = definitions[ref]
            self.assertEqual(projected, data)

    def test_no_projection_if_ambiguous_or_not_smaller(self):
        for item in [context(1), dict(nodes=[{},{}]),
                     dict(context(3),role_definitions={}),
                     dict(nodes=[dict(candidates=[dict(worker={'id':'x'},reviewer={'id':'y'})])]*2)]:
            self.assertIs(compact_roles(item),item)

    def test_metadata_changes_are_distinct(self):
        item=json.loads(json.dumps(context(4)))
        item['nodes'][2]['candidates'][0]['worker']['version']='3'
        self.assertEqual(len(compact_roles(item)['role_definitions']),5)

    def test_worker_and_research_payloads_unchanged(self):
        for data in [dict(assignment=dict(context=dict(kind='tests',id='test'))),
                     dict(sources=[], nodes=context(3)['nodes'])]:
            self.assertEqual(json.loads(prompt_bytes('task',data))['input'],data)

    def test_shared_completion_only_on_lossless_plan_review(self):
        for count in range(2, 9):
            original = context(count)
            for node in original['nodes']:
                node['done'] = '전체 검증 및 통합 후 독립 검수 ' * 8
            data = dict(assignment=dict(context=original), plan={}, plan_digest='h')
            before = digest(data)
            result = prompt_bytes('review', data)
            self.assertEqual(digest(data), before)
            ctx = json.loads(result)['input']['assignment']['context']
            common = ctx.pop('done_for_all_nodes')
            self.assertTrue(all('done' not in n for n in ctx['nodes']))
            for node in ctx['nodes']:
                node['done'] = common
            self.assertEqual(ctx, compact_roles(original))
            self.assertEqual(result, prompt_bytes('review',json.loads(json.dumps(data,sort_keys=True))))
            del data['plan_digest']
            self.assertNotIn(b'done_for_all_nodes', prompt_bytes('review',data))

    def test_distinct_or_ambiguous_completion_is_never_collapsed(self):
        from role_refs import shared_completion
        for a,b in [('x','x'), ('a'*60,'a'*60+' '), (None,None), ('','')]:
            item=dict(nodes=[dict(done=a),dict(done=b)])
            self.assertIs(shared_completion(item),item)
        item=dict(nodes=[dict(done='a'*60)]*2,done_for_all_nodes='original')
        self.assertIs(shared_completion(item),item)
