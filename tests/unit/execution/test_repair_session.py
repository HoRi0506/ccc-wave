import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import repair_session
import repair_transport
from prompt_bytes import prompt_bytes


class SessionScope(unittest.TestCase):
    def setUp(self):
        self.peer = SimpleNamespace(
            lock=threading.Lock(), repair_answers=True, assignment={'id': 1},
            pins=['fixed'], turn=Mock(return_value=0))
        self.role = dict(provider='claude', model='opus', effort='medium', role='work')
        self.data = dict(task={'files':['a']}, sources={'a':'old'*600}, assignment={'id':1})
        self.reply = {'files':{'a':'new'}}
        self.normal = Mock(return_value=('fresh', self.reply))
        self.send = Mock(return_value=('parent', self.reply))
        for obj in [patch.dict(os.environ, CCC_CLAUDE_REPAIR_FORK='1'),
                    patch.object(repair_transport, 'invoke', self.send)]:
            obj.start()
            self.addCleanup(obj.stop)

    def call(self, lane=1, stage='work', text=None):
        if text is None:
            text=prompt_bytes('files only',self.data,worker_provider='claude')
        return repair_session.dispatch(self.peer,stage,lane,self.role,self.data,
                                       text,lambda:False,self.normal)[0]

    def prepare(self):
        self.assertEqual(self.call(), 'parent')
        self.peer.turn.return_value = 1
        self.data.update(previous=self.reply,findings=['adjust'])
        self.send.return_value = ('child', self.reply)

    def test_single_use(self):
        self.prepare()
        self.assertEqual(self.call(), 'child')
        self.assertEqual(self.call(), 'fresh')
        self.assertEqual(self.send.call_count, 2)
        first, second = self.send.call_args_list
        self.assertEqual(first.kwargs["cwd"], second.kwargs["cwd"])
        self.assertFalse(os.path.exists(first.kwargs["cwd"]))
        self.assertIn('parent', list(second.args) + list(second.kwargs.values()))

    def test_wrong_lane_and_reviewer(self):
        self.prepare()
        self.assertEqual(self.call(2), 'fresh')
        self.assertEqual(self.call(stage='review'), 'fresh')

    def test_source_change(self):
        self.prepare()
        self.data['sources']['a']='changed'
        self.assertEqual(self.call(), 'fresh')

    def test_model_change(self):
        self.prepare()
        self.role['model']='other'
        self.assertEqual(self.call(), 'fresh')

    def test_answer_mismatch(self):
        self.prepare()
        self.data['previous']={'files':{'a':'other'}}
        self.assertEqual(self.call(), 'fresh')

    def test_no_second_charge_after_failure(self):
        self.prepare()
        self.send.side_effect=ValueError('failed')
        with self.assertRaises(ValueError):
            self.call()
        self.normal.assert_not_called()

    def test_disabled_or_out_of_scope(self):
        self.assertEqual(self.call(text=b'x'*131073),'fresh')
        self.role['provider']='codex'
        self.assertEqual(self.call(),'fresh')
        self.role['provider']='claude'
        os.environ.pop('CCC_CLAUDE_REPAIR_FORK')
        self.assertEqual(self.call(),'fresh')
        self.send.assert_not_called()

    def test_expired(self):
        self.prepare()
        import time
        later=time.monotonic()+901
        with patch('repair_session.time.monotonic',return_value=later):
            self.assertEqual(self.call(),'fresh')

    def test_separate_request(self):
        self.prepare()
        self.peer=SimpleNamespace(lock=threading.Lock(),repair_answers=True,
                                  assignment={'id':1},pins=['fixed'],
                                  turn=Mock(return_value=1))
        self.assertEqual(self.call(),'fresh')

    def test_race(self):
        from concurrent.futures import ThreadPoolExecutor
        self.prepare()
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(self.call,[1,1])),['child','fresh'])

    def test_retention_failure_keeps_result(self):
        with patch('repair_session.threading.Timer.start',side_effect=RuntimeError):
            self.prepare()
        self.assertEqual(self.call(),'fresh')
        self.assertFalse(os.path.exists(self.send.call_args.kwargs['cwd']))

    def test_scope_change(self):
        self.prepare()
        self.data['assignment']['id']=2
        self.assertEqual(self.call(),'fresh')
