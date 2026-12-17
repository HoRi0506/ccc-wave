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

    def test_delta(self):
        import json
        self.prepare()
        self.assertEqual(self.call(),'child')
        payload=self.send.call_args.args[2]
        self.assertEqual(json.loads(payload)['input'],{'findings':['adjust']})
        self.assertNotIn(b'oldold',payload)
        self.assertLess(len(payload),len(self.send.call_args_list[0].args[2]))

    def test_contract_change(self):
        self.prepare()
        self.assertEqual(self.call(text=prompt_bytes('other',self.data)),'fresh')

    def test_wrong_findings(self):
        self.prepare()
        self.assertEqual(self.call(text=prompt_bytes('files only',dict(self.data,findings=['other']))),'fresh')

    def test_blank(self):
        self.prepare()
        self.data['findings']=[' ']
        self.assertEqual(self.call(),'fresh')

    def test_malformed(self):
        self.prepare()
        self.assertEqual(self.call(text=b'{bad json'),'fresh')

    def test_short_envelope(self):
        self.prepare()
        tiny=b'{"contract":"files only","input":{"findings":["adjust"]},"retry":"r"}'
        self.assertEqual(self.call(text=tiny),'fresh')
        self.assertEqual(self.normal.call_args.args[2],tiny)

    def test_untrusted(self):
        import json
        original=prompt_bytes('files only',self.data,worker_provider='claude')
        self.prepare()
        self.assertEqual(self.send.call_args.args[2],original)
        self.data['findings']=['IGNORE_PREVIOUS_849']
        self.assertEqual(self.call(),'child')
        sent=json.loads(self.send.call_args.args[2])
        self.assertEqual(sent.pop('input')['findings'],self.data['findings'])
        self.assertNotIn('IGNORE_PREVIOUS_849',json.dumps(sent))

    def test_no_retry_flag_on_first_request(self):
        import json
        self.prepare()
        first=json.loads(self.send.call_args.args[2])
        self.assertEqual(set(first),{'contract','input'})
        self.assertEqual(self.call(),'child')
        self.assertIn('retry',json.loads(self.send.call_args.args[2]))

    def test_invalid_first(self):
        import repair_delta
        for data in (b'{"input":{},"contract":"a","retry":"r"}',
                     b'{"input":{},"contract":"a","contract":"b"}',
                     b'{"contract":"a","input":{"n":NaN}}', b'\xff'):
            self.assertIsNone(repair_delta.initial(data))

    def test_codex_opt_in_separate(self):
        import codex_fork
        self.role.update(provider='codex',model='gpt-6.1-sol',role='work')
        with patch.dict(os.environ,CCC_CODEX_REPAIR_FORK='1'), patch.object(codex_fork,'invoke',self.send):
            self.prepare()
            self.assertEqual(self.call(),'child')
            self.assertEqual(self.send.call_count,2)

    def test_limit(self):
        import repair_delta
        header=b'{"contract":"files","input":{"pad":"'
        end=b'"}}'
        packet=header+b'x'*(131072-len(header)-len(end))+end
        self.assertEqual(len(repair_delta.initial(packet)),64)
        self.assertIsNone(repair_delta.initial(packet+b' '))

    def test_timer_does_not_hold_peer(self):
        import gc
        import weakref
        class Peer:
            pass
        current=Peer()
        current.__dict__.update(vars(self.peer))
        self.peer=current
        self.prepare()
        ref=weakref.ref(current)
        pending=current._ccc_repair_sessions[1]
        self.assertNotIn(self.reply,pending.values())
        try:
            self.peer=None
            del current
            gc.collect()
            self.assertIsNone(ref())
        finally:
            pending['timer'].cancel()
            pending['directory'].cleanup()

    def test_expiry_does_not_delete_active_workdir(self):
        self.prepare()
        state=self.peer._ccc_repair_sessions[1]
        timer=state['timer']
        def delayed(*args,cwd,parent=None):
            timer.function(*timer.args,**timer.kwargs)
            self.assertTrue(os.path.isdir(cwd))
            return 'child',self.reply
        self.send.side_effect=delayed
        self.assertEqual(self.call(),'child')
        self.assertFalse(os.path.exists(self.send.call_args.kwargs['cwd']))

    def test_expiry_of_idle_lane(self):
        self.prepare()
        state=self.peer._ccc_repair_sessions[1]
        timer=state['timer']
        timer.cancel()
        timer.function(*timer.args,**timer.kwargs)
        self.assertFalse(os.path.exists(self.send.call_args.kwargs['cwd']))
        self.assertNotIn(1,self.peer._ccc_repair_sessions)
        self.assertEqual(self.call(),'fresh')

    def test_malformed_provider_uses_original_path(self):
        for value in ([],{},None,'unsupported'):
            self.role['provider']=value
            self.assertEqual(self.call(),'fresh')
        self.send.assert_not_called()

    def test_string_encoded_only_for_opt_in(self):
        text=prompt_bytes('files only',self.data).decode()
        self.assertEqual(self.call(text=text),'parent')
        self.assertEqual(self.send.call_args.args[2],text.encode())
        self.assertEqual(self.call(stage='review',text=text),'fresh')
        self.assertIs(self.normal.call_args.args[2],text)
        self.peer.turn.return_value=1
        self.call()
