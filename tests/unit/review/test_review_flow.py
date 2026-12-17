"""Offline timing checks use synchronization events, never model calls."""
import contextlib
import threading
import unittest
from unittest.mock import Mock, patch

import flow
from candidate import RevisionRequired, can_correct
from plan import prepare


class Reviews(unittest.TestCase):
    @patch('dependencies.live_capacity',new=lambda:2)
    @patch('dependencies.extra_slot',new=lambda:contextlib.nullcontext(True))
    def test_reviews(self):
        for level in ('selective','full'):
            with self.subTest(level=level):
                self.exercise(level)

    def exercise(self,level):
        source = dict(url='https://example.org/table',published=None,checked='2025-01-01',
                      locator='line',excerpt='evidence')
        plan = dict(mode='research',level=level,sources=[source],tasks=[
            dict(question=p,provider=p) for p in ('codex','claude')])
        roles, originals = prepare(plan)
        reviewed = threading.Event()
        simultaneous = threading.Barrier(2)
        calls = {}
        def answer(stage,lane,role,instruction,data):
            if level=='full' and lane==2:
                self.assertTrue(reviewed.wait(4))
            claim = dict(source,key='same',value=str(lane),conditions={})
            del claim['excerpt']
            return dict(question=data['question'],claims=[claim],limitations=['limit'+str(lane)])
        def verify(stage,data,lane,reviewer):
            self.assertEqual(reviewer,roles[lane-1][1])
            self.assertEqual(data['limitations'],['limit'+str(lane)])
            calls[lane]=data['selected'][0]['value']
            if lane==1:
                reviewed.set()
            simultaneous.wait(timeout=4)
        result = flow.collect(Mock(call=answer,approve=verify,cancel=threading.Event()),plan,roles,originals)
        self.assertEqual(calls,{1:'1',2:'2'})
        self.assertTrue(result['report']['conflicts'])

    @patch('dependencies.live_capacity',new=lambda:2)
    @patch('dependencies.extra_slot',new=lambda:contextlib.nullcontext(True))
    def test_code_full_parallel_review(self):
        """독립 작업의 동시 진행, 조기 교차 검수, 소스 분리와 결과 합침을 검증한다."""
        tasks = [dict(question='a',provider='codex',files=['a.py']),
                 dict(question='b',provider='claude',files=['b.py'])]
        plan = dict(mode='code',level='full',tasks=tasks)
        originals = {'a.py':'x=1','b.py':'y=1'}
        roles = [[dict(provider='codex'),dict(provider='claude')],
                 [dict(provider='claude'),dict(provider='codex')]]
        simultaneous = threading.Barrier(2)
        first_review = threading.Event()
        second_done = threading.Event()
        verified = [threading.Event(),threading.Event()]
        replies = [{'files':{'a.py':'x=2'}},{'files':{'b.py':'y=2'}}]

        def work(stage,lane,worker,instruction,data):
            self.assertEqual(stage,'work')
            self.assertIn(lane,(1,2))
            task = tasks[lane-1]
            sources = {name:originals[name] for name in task['files']}
            self.assertEqual(worker,roles[lane-1][0])
            self.assertEqual(data,dict(task=task,sources=sources))
            simultaneous.wait(timeout=4)
            if lane==2:
                self.assertTrue(first_review.wait(4))
                second_done.set()
            return replies[lane-1]

        def event(stage,status,lane,worker):
            self.assertEqual((stage,status),('work','verified'))
            self.assertIn(lane,(1,2))
            self.assertEqual(worker,roles[lane-1][0])
            verified[lane-1].set()

        def review(stage,data,lane,reviewer):
            self.assertEqual(stage,'review')
            self.assertIn(lane,(1,2))
            task = tasks[lane-1]
            sources = {name:originals[name] for name in task['files']}
            self.assertEqual(reviewer,roles[lane-1][1])
            self.assertEqual(data,dict(task=task,originals=sources,candidate=replies[lane-1]))
            self.assertTrue(verified[lane-1].is_set())
            if lane==1:
                self.assertFalse(second_done.is_set())
                first_review.set()
            else:
                self.assertTrue(second_done.is_set())

        peers = Mock(cancel=threading.Event())
        peers.call.side_effect = work
        peers.event.side_effect = event
        peers.approve.side_effect = review
        result = flow.collect(peers,plan,roles,originals)
        self.assertEqual(result,dict(state='reviewed_candidates',files={'a.py':'x=2','b.py':'y=2'}))
        self.assertTrue(first_review.is_set())
        self.assertTrue(second_done.is_set())
        self.assertEqual(peers.call.call_count,2)
        self.assertEqual(peers.event.call_count,2)
        self.assertEqual(peers.approve.call_count,2)

    def test_bounded_repair(self):
        task = dict(question='change',provider='codex',files=['x.py'])
        plan = dict(mode='code',repair=True,tasks=[task])
        roles = [[dict(provider='codex'),dict(provider='claude')]]
        self.assertEqual(flow.budget(plan,roles),7)
        for repair,reject_again in [(False,False),(True,False),(True,True)]:
            plan['repair']=repair
            peers = Mock(cancel=threading.Event())
            peers.call.side_effect=[{'files':{'x.py':s}} for s in ['bad','good']]
            reject=RevisionRequired(['check'])
            peers.approve.side_effect=[reject,reject if reject_again else None]
            if not repair or reject_again:
                with self.assertRaises(RevisionRequired):
                    flow.collect(peers,plan,roles,{'x.py':'old'})
            else:
                result=flow.collect(peers,plan,roles,{'x.py':'old'})
                self.assertEqual(result['files'],{'x.py':'good'})
                self.assertEqual(peers.call.call_args.args[-1]['findings'],['check'])
                self.assertEqual(peers.call.call_args.args[2],roles[0][0])
            self.assertEqual(peers.approve.call_count,2 if repair else 1)

    def test_no_retry_for_protocol_errors(self):
        for reply in [{},dict(verdict='revise',findings=[]),dict(verdict='pass',findings=['x']),
                      dict(verdict='revise',findings=[None]),dict(verdict='revise',findings=[' '])]:
            self.assertFalse(can_correct(reply))
        self.assertTrue(can_correct(dict(verdict='revise',findings=['fix'])))

    def test_older_viewer_fallback_preserves_valid_slots(self):
        from unittest.mock import patch
        import board_health
        values=['대화','API 확인','작업','']
        with patch.dict('os.environ',CCC_AUTO_VIEW_ENDPOINT='/tmp/test'):
            with patch.object(board_health,'probe',return_value='legacy'):
                self.assertEqual(board_health.compatibility_titles(values,'/tmp/test'),
                                 ['대화','코드 변경과 검증','작업',''])
            with patch.object(board_health,'probe',return_value='0.0.8'):
                self.assertEqual(board_health.compatibility_titles(values,'/tmp/test'),values)
