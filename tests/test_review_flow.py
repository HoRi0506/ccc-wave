"""Offline timing checks use synchronization events, never model calls."""
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
import flow
from candidate import RevisionRequired, can_correct
from plan import prepare


class Reviews(unittest.TestCase):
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
        result = flow.collect(Mock(call=answer,approve=verify),plan,roles,originals)
        self.assertEqual(calls,{1:'1',2:'2'})
        self.assertTrue(result['report']['conflicts'])

    def test_bounded_repair(self):
        task = dict(question='change',provider='codex',files=['x.py'])
        plan = dict(mode='code',repair=True,tasks=[task])
        roles = [[dict(provider='codex'),dict(provider='claude')]]
        self.assertEqual(flow.budget(plan,roles),7)
        for repair,reject_again in [(False,False),(True,False),(True,True)]:
            plan['repair']=repair
            peers = Mock()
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
            with patch.object(board_health,'probe',return_value='0.0.7'):
                self.assertEqual(board_health.compatibility_titles(values,'/tmp/test'),values)
