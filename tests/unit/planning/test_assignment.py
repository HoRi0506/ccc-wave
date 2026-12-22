"""Offline assignments are bound to their plan, session and declared source contents."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from assignment import command, draft
import role_catalog


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.left = dict(id='logic',kind='implement',size='large',done='tests pass',
                         question='fix result',files=['logic.py'])
        self.right = dict(id='cases',kind='tests',size='small',done='regression covered',
                          question='add cases',files=['test_logic.py'])
        self.plan = dict(mode='code',root=str(self.root),level='full',repair=True,
                         tasks=[self.left,self.right])
        for name in ('logic.py','test_logic.py'):
            (self.root/name).write_text('pass')
        self.enter(patch.dict(os.environ,CODEX_THREAD_ID='demo'))
        self.enter(patch('assignment.active',return_value=None))

    def enter(self, context):
        self.addCleanup(context.stop)
        return context.start()

    def test_no_calls_or_eager_prompt_listing(self):
        with patch('peers.images',side_effect=AssertionError),patch('peers.Peers.call',side_effect=AssertionError):
            with patch.object(Path,'read_bytes',side_effect=AssertionError):
                catalog = command(['roles'])['roles']
            self.assertEqual(len({r['id'] for r in catalog}),6)
            for item in catalog:
                self.assertTrue(command(['roles',item['id']])['instructions'])
            table = draft(self.plan)['table']
            self.assertFalse(table['dispatchable'])
            self.assertEqual(table['model_calls'],0)
            self.assertEqual(table['max_calls'],11)
            self.assertEqual(table['groups'],[['logic','cases']])
            a,b = table['nodes']
            self.assertNotEqual(a['scope_key'],b['scope_key'])
            self.assertEqual(a['candidates'][0]['reviewer']['id'],'claude-odyssey')
            self.assertEqual(b['candidates'][0]['reviewer']['id'],'codex-verifier')
            self.assertEqual(b['candidates'][0]['worker']['id'],'test-writer')

    def test_brief_is_public_metadata_only(self):
        from assignment import compile_plan
        from public_labels import public_briefs
        baseline = draft(self.plan)['sha256']
        self.left['brief'] = '중복된 주문은 한 번만 기록'
        table, plan, _, _ = compile_plan(self.plan)
        self.assertNotEqual(baseline,table['sha256'])
        self.assertNotIn('brief',plan['tasks'][0])
        self.assertEqual(public_briefs({'source':self.plan}),[self.left['brief'],None])
        for bad in [None, True, 'private/path', 'name@domain', 'token12345678901', '가'*49]:
            self.left['brief'] = bad
            with self.assertRaises(ValueError):
                draft(self.plan)
            self.assertEqual(public_briefs({'source':self.plan}),[None,None])

    def test_order_dependency_errors_keep_exact_evidence_error(self):
        from assignment import order
        from research import EvidenceError
        graphs = [
            [dict(id='a',depends_on=['b']),dict(id='b',depends_on=['a'])],
            [dict(id='a',depends_on=['missing'])],
            [dict(id='a'),dict(id='b',depends_on=['a','missing'])],
            [dict(id='a',depends_on=['b','missing']),
             dict(id='b',depends_on=['a'])],
        ]
        with patch('native_metrics.call',return_value=None):
            for tasks in graphs:
                with self.subTest(tasks=tasks):
                    with self.assertRaises(EvidenceError) as error:
                        order(tasks)
                    self.assertIs(type(error.exception),EvidenceError)
                    self.assertEqual(str(error.exception),'cycle or unknown dependency')

    def test_order_eight_lane_chain_uses_one_native_stage_plan(self):
        from assignment import order
        tasks = [
            dict(id='lane'+str(i),
                 depends_on=['lane'+str(i-1)] if i else [])
            for i in range(8)
        ]
        with patch('native_metrics.call',return_value=0x87654321) as native:
            self.assertEqual(order(tasks),[[task['id']] for task in tasks])
        native.assert_called_once_with('ccc_stage_plan',8,0x04020100,0x40201008)

    def test_graph(self):
        self.left['depends_on'] = ['cases']
        self.assertEqual(draft(self.plan)['table']['groups'],[['cases'],['logic']])
        self.right['depends_on'] = ['logic']
        with self.assertRaises(ValueError):
            draft(self.plan)
        for dep in ('unknown','logic'):
            self.left['depends_on'] = [dep]
            with self.assertRaises(ValueError):
                draft(self.plan)

    def test_overlap(self):
        self.left['files'] = self.right['files']
        with self.assertRaises(ValueError):
            draft(self.plan)

    def test_missing_or_changed_role(self):
        with patch.object(role_catalog,'ROOT',self.root):
            with self.assertRaises(ValueError):
                draft(self.plan)
            (self.root/'planner.md').write_text('modified')
            with self.assertRaises(ValueError):
                command(['roles','planner'])
        with self.assertRaises(ValueError):
            command(['roles','../logic'])

    def test_reject_forced_reviewer_and_session(self):
        for name in ['reviewer','session','worker','tools','model','effort']:
            with patch.dict(self.left,{name:'codex'}),self.assertRaises(ValueError):
                draft(self.plan)
        with patch('assignment.session',return_value=None),self.assertRaises(ValueError):
            draft(self.plan)

    def test_recompute_before_accepting(self):
        data = draft(self.plan)
        src,dst = self.root/'input',self.root/'table'
        src.write_text(json.dumps(self.plan))
        dst.write_text(json.dumps(data))
        args = ['check-assign',str(src),str(dst),data['sha256']]
        self.assertEqual(command(args)['state'],'consistent')
        with patch.dict(os.environ,CODEX_THREAD_ID='other'),self.assertRaises(ValueError):
            command(args)
        with patch.dict(role_catalog.HASHES,{'claude-worker':'0'*64}),self.assertRaises(ValueError):
            command(args)
        with patch.dict(self.left,provider='claude'),self.assertRaises(ValueError):
            src.write_text(json.dumps(self.plan))
            command(args)
        src.write_text(json.dumps(self.plan))
        reviewer = data['table']['nodes'][0]['candidates'][0]['reviewer']
        reviewer['provider'] = 'codex'
        dst.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            command(args)
        dst.write_text(json.dumps(draft(self.plan)))
        (self.root/'logic.py').write_text('changed')
        with self.assertRaises(ValueError):
            command(args)


class AgentSkillTests(unittest.TestCase):
    def test_bind(self):
        from assignment import lane
        import worker_policy
        task = dict(id='fix',kind='repair',size='small',done='pass',files=['x.py'],
                    question='repair missing value',skills='auto')
        node, clean = lane(task,'scope',worker_policy.defaults())
        self.assertEqual(node['skills'], ['systematic-debugging','verification-evidence'])
        self.assertIn('earliest supported cause', clean['question'])
        self.assertNotIn('test-design', clean['question'])
        self.assertNotIn('skills', clean)
        task['skills'] = ['../other']
        with self.assertRaises(ValueError):
            lane(task,'scope',worker_policy.defaults())
