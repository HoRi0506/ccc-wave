import sys
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import Mock, patch

import codex_fork


def require(value, reason):
    if not value:
        raise ValueError(reason)


class WorkerFork(unittest.TestCase):
    def setUp(self):
        self.role=dict(provider='codex',model='gpt-6.1-sol',effort='high',role='work')
        self.parent=str(uuid.uuid4())
        self.execute=Mock(return_value=b'{}')
        self.parse=Mock(return_value=(str(uuid.uuid4()),{'files':{}}))
        api=SimpleNamespace(WORKER=self.role['model'],require=require,execute=self.execute,
                            executable=lambda *_:'codex',heartbeat=lambda *_:None,
                            parse_codex=self.parse)
        mocks=patch.dict(sys.modules,cgo_peer=api,cgo_usage=SimpleNamespace(observe=lambda *_:None))
        mocks.start()
        self.addCleanup(mocks.stop)

    def call(self,parent=None):
        return codex_fork.invoke({},self.role,b'input',lambda:False,'/private',parent)

    def test_separate_child(self):
        self.call()
        initial=self.execute.call_args.args[0]
        self.assertNotIn('--ephemeral',initial)
        self.call(self.parent)
        args=self.execute.call_args.args[0]
        self.assertEqual(args[:5],['codex','exec','--sandbox','read-only','fork'])
        self.assertEqual(args[-2:],[self.parent,'-'])
        for option in ['--ephemeral','--ignore-user-config','--json']:
            self.assertIn(option,args)

    def test_no_alias_or_review(self):
        for value in ['latest','--last','',self.parent.upper()]:
            with self.assertRaises(ValueError):
                self.call(value)
        self.role['role']='review'
        with self.assertRaises(ValueError):
            self.call(self.parent)
        self.execute.assert_not_called()

    def test_replay_rejected(self):
        self.parse.return_value=(self.parent,{})
        with self.assertRaises(ValueError):
            self.call(self.parent)
        self.execute.assert_called_once()

    def test_effort_allowlist(self):
        for value in (None,'', 'high ', 'high"', 1, [], 'unknown'):
            self.role['effort']=value
            with self.assertRaises(ValueError):
                self.call()
        self.execute.assert_not_called()
        for value in ('medium','high','xhigh'):
            self.role['effort']=value
            self.call()
            self.assertIn(f'model_reasoning_effort="{value}"',self.execute.call_args.args[0])
