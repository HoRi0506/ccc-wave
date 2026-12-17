"""Offline contract tests. No provider, account or network access."""
from contextlib import nullcontext
import datetime
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import flow
import plan


class Fixture:
    calls = 0
    barrier = None
    decisions = []
    url = 'https://example.org/table'

    def __init__(self,*args):
        self.cancel = threading.Event()
        self.folder = args[0] if args else None

    def verify(self, *args):
        pass

    def complete(self,status):
        return "pending"

    def event(self,*args):
        pass

    def approve(self,stage,data,lane=0,reviewer=None):
        if stage == 'odyssey':
            session = 'a'*64
            (self.folder/'sessions').mkdir(exist_ok=True)
            plan.save(self.folder/'sessions'/session, dict(stage=stage,lane=0))
            plan.save(self.folder/'odyssey-0.json', dict(session=session,ordinal=1,
                      role=plan.selection('claude',True),request=plan.digest(data),
                      reply=dict(verdict='pass',findings=[])))
        self.decisions.append((stage,lane,reviewer))

    def call(self,stage,lane,role,instruction,data):
        if self.barrier:
            self.barrier.wait(timeout=5)
        if 'sources' in data and 'task' in data:
            return dict(files={k:v+'\n# edited\n' for k,v in data['sources'].items()})
        claim = dict(data['sources'][0])
        claim.pop('excerpt')
        return dict(question=data['question'], claims=[dict(claim, key='k',value=str(lane),
                    conditions={})],limitations=[])


class Wave(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root/'project'
        self.project.mkdir()
        self.folder = self.root/'run'
        self.folder.mkdir()
        self.file = self.project/'maths.py'
        self.file.write_text('x = 1\n')
        self.code = dict(mode='code',level='full',root=str(self.project),
                         tasks=[dict(question='change x',provider='codex',files=['maths.py'])])
        self.research = dict(mode='research',level='selective',sources=[
            dict(url=Fixture.url,published=None,checked=datetime.date.today().isoformat(),
                 locator='table',excerpt='two experiments')],
            tasks=[dict(question='experiment '+p,provider=p) for p in ('codex','claude')])
        Fixture.decisions = []
        Fixture.barrier = None
        for patched in (patch.object(flow,'Peers',Fixture),patch.object(flow,'images',return_value=[])):
            patched.start()
            self.addCleanup(patched.stop)

    @patch('dependencies.live_capacity', return_value=2)
    @patch('dependencies.extra_slot', side_effect=lambda: nullcontext(True))
    def test_parallel_selective(self, _slot, _capacity):
        Fixture.barrier = threading.Barrier(2)
        head = flow.ready(self.research,self.folder)['head']
        result = flow.go(self.folder,head)
        self.assertEqual(result['state'],'evidence_collected')
        self.assertEqual(sorted(r[2]['provider'] for r in Fixture.decisions if r[0]=='review'),
                         ['claude','codex'])
        with self.assertRaises(FileExistsError):
            flow.go(self.folder,head)
        flow.finish(self.folder,head,result['result_hash'],'verified')

    def test_light_has_no_result_reviewer(self):
        self.research['level']='light'
        head = flow.ready(self.research,self.folder)['head']
        flow.go(self.folder,head)
        self.assertEqual([r[0] for r in Fixture.decisions],['odyssey'])

    def test_no_undisclosed_sources(self):
        self.research['root']=str(self.project)
        with self.assertRaises(ValueError):
            plan.prepare(self.research)

    def test_uncited_result(self):
        head = flow.ready(self.research,self.folder)['head']
        bad = dict(question='experiment codex',claims=[],limitations=[])
        with patch.object(Fixture,'call',return_value=bad), self.assertRaises(ValueError):
            flow.go(self.folder,head)
        self.assertFalse((self.folder/'result.json').exists())

    def test_code_cannot_claim_pass_without_checks(self):
        head = flow.ready(self.code,self.folder)['head']
        result = flow.go(self.folder,head)
        with self.assertRaisesRegex(ValueError,"small regular file"):
            flow.finish(self.folder,head,result['result_hash'],'verified')
        self.assertEqual(self.file.read_text(),'x = 1\n')
        self.assertEqual(Fixture.decisions[-1][2]['provider'],'claude')

    def test_unchanged_reference(self):
        ref = self.project/'ref.py'
        ref.write_text('')
        self.code['tasks'][0]['files'].append('ref.py')
        roles, original = plan.prepare(self.code)
        answer = {'files':dict(original, **{'maths.py':'x = 42'})}
        with patch.object(Fixture,'call',return_value=answer):
            result = flow.collect(Fixture(),self.code,roles,original)
        self.assertEqual(result['files'], {'maths.py':'x = 42'})

    def test_cancel_oversize_and_noop(self):
        roles, original = plan.prepare(self.code)
        for body in ('x'*81921, 'x = 1\n'):
            peers = Fixture()
            answer = {'files':{'maths.py':body}}
            with patch.object(Fixture,'call',return_value=answer), self.assertRaises(ValueError):
                flow.collect(peers,self.code,roles,original)
            self.assertTrue(peers.cancel.is_set())

    @patch('dependencies.live_capacity', return_value=2)
    @patch('dependencies.extra_slot', side_effect=lambda: nullcontext(True))
    def test_cancel_other_lane(self, _slot, _capacity):
        peers = Fixture()
        barrier = threading.Barrier(2)
        def invalid(stage,lane,role,prompt,data):
            barrier.wait(timeout=5)
            if lane == 1:
                raise ValueError('failed')
            self.assertTrue(peers.cancel.wait(3))
            return {}
        roles, original = plan.prepare(self.research)
        with patch.object(peers,'call',side_effect=invalid), self.assertRaises(ValueError):
            flow.collect(peers,self.research,roles,original)
        self.assertTrue(peers.cancel.is_set())

    def test_serial_dispatch_capacity_and_slot(self):
        (self.project/'other.py').write_text('y = 1\n')
        self.code['tasks'].append(dict(question='change y',provider='claude',files=['other.py']))
        for spec in (self.code, self.research):
            roles, original = plan.prepare(spec)
            for capacity, available in ((1, True), (2, False)):
                with self.subTest(mode=spec['mode'], capacity=capacity, slot=available):
                    peers = Fixture()
                    order = []
                    Fixture.decisions = []
                    def call(*args):
                        order.append(('start', args[1]))
                        answer = Fixture.call(peers, *args)
                        order.append(('done', args[1]))
                        return answer
                    def invalid(*args):
                        order.append(('start', args[1]))
                        raise ValueError('failed')
                    with patch('dependencies.live_capacity', return_value=capacity), \
                         patch('dependencies.extra_slot', side_effect=lambda: nullcontext(available)):
                        with patch.object(peers, 'call', side_effect=call):
                            result = flow.collect(peers, spec, roles, original)
                        self.assertEqual(order, [('start', 1), ('done', 1),
                                                 ('start', 2), ('done', 2)])
                        self.assertEqual([(stage, lane) for stage, lane, _ in Fixture.decisions],
                                         [('review', 1), ('review', 2)])
                        self.assertFalse(peers.cancel.is_set())
                        if spec['mode'] == 'code':
                            self.assertEqual(result['files'],
                                             {name: body+'\n# edited\n'
                                              for name, body in original.items()})
                        order.clear()
                        Fixture.decisions = []
                        with patch.object(peers, 'call', side_effect=invalid), \
                             self.assertRaisesRegex(ValueError, 'failed'):
                            flow.collect(peers, spec, roles, original)
                        self.assertEqual(order, [('start', 1)])
                        self.assertEqual(Fixture.decisions, [])
                        self.assertTrue(peers.cancel.is_set())

    def test_drift(self):
        head = flow.ready(self.code,self.folder)['head']
        self.file.write_text('x = 2\n')
        with self.assertRaises(ValueError):
            flow.go(self.folder,head)
        self.assertFalse((self.folder/'reserved.json').exists())

    def test_overlap_and_escape(self):
        self.code['tasks'] *= 2
        with self.assertRaises(ValueError):
            plan.prepare(self.code)
        self.code['tasks'].pop()
        for name in ['../maths.py','/tmp/maths.py','secrets.py']:
            self.code['tasks'][0]['files']=[name]
            with self.assertRaises(ValueError):
                plan.prepare(self.code)


if __name__ == '__main__':
    unittest.main()
