import json
import sys
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch
import repair_transport


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


class Transport(unittest.TestCase):
    def setUp(self):
        self.role=dict(provider='claude',model='fixed',effort='medium')
        self.event={}
        def execute(argv, prompt, cwd, **kwargs):
            self.argv=argv
            return json.dumps(dict(dict(session_id=argv[argv.index('--session-id')+1],
                                  type='result',subtype='success',is_error=False,
                                  modelUsage={'fixed':{}},num_turns=1,result='{}'),
                                  **self.event))
        api=SimpleNamespace(executable=lambda *_:'cli', REVIEWER='fixed',require=require,
                            execute=execute, heartbeat=lambda *_:None, decode=json.loads)
        usage=SimpleNamespace(observe=lambda *_:None)
        modules=patch.dict(sys.modules, cgo_peer=api, cgo_usage=usage)
        modules.start()
        self.addCleanup(modules.stop)

    def send(self,parent=None):
        return repair_transport.invoke({},self.role,b'{}',lambda:False,'/fixture',parent)

    def test_fork(self):
        sid,_=self.send()
        self.assertNotIn('--no-session-persistence',self.argv)
        child,_=self.send(sid)
        self.assertNotEqual(sid,child)
        self.assertEqual(self.argv[self.argv.index('--resume')+1],sid)
        for flag in ('--fork-session','--no-session-persistence','--strict-mcp-config'):
            self.assertIn(flag,self.argv)
        self.assertEqual(self.argv[self.argv.index('--tools')+1],'')

    def test_reject_invalid_id(self):
        for parent in ('latest','',str(uuid.uuid1()),'--help'):
            with self.assertRaises(ValueError):
                self.send(parent)

    def test_reject_other_result(self):
        for self.event in [dict(session_id=str(uuid.uuid4())),dict(num_turns=2),
                           dict(modelUsage={'other':{}}),dict(is_error=True)]:
            with self.assertRaises(ValueError):
                self.send(str(uuid.uuid4()))
