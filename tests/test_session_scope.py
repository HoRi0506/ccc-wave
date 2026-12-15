import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
import flow
import session_scope as scope
import public_labels
from test_wave import Fixture


class Scoped(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home/'workspace'
        for name in ('alpha','beta','gamma'):
            sub = self.root/name
            sub.mkdir(parents=True)
            (sub/'code.py').write_text('x = 1')
        self.run = self.home/'run'
        self.run.mkdir()
        Fixture.barrier = None
        Fixture.decisions = []
        for change in (patch.dict(os.environ,HOME=str(self.home),CODEX_THREAD_ID='thread-a',
                                  CCC_SESSION_ID='same-fallback'),
                       patch.object(scope,'BASE',self.home/'scopes'),
                       patch.object(flow,'Peers',Fixture),patch.object(flow,'images',return_value=[])):
            change.start()
            self.addCleanup(change.stop)
        self.plan = dict(mode='code',level='full',root=str(self.root/'alpha'),
                         tasks=[dict(question='edit',provider='codex',files=['code.py'])])

    def select(self,*folders):
        return scope.configure('select',[str(self.root),*folders])

    def test_two_sessions_and_same_folder_cross_resume(self):
        self.select('alpha','gamma')
        head = flow.ready(self.plan,self.run)['head']
        with patch.dict(os.environ,CODEX_THREAD_ID='thread-b'):
            self.assertIsNone(scope.active())
            self.select('beta')
            with self.assertRaises(ValueError):
                flow.go(self.run,head)
            self.select('alpha')
            with self.assertRaises(ValueError):
                flow.go(self.run,head)
        self.assertFalse((self.run/'reserved.json').exists())
        self.assertEqual(scope.active()['folders'],['alpha','gamma'])
        self.select('gamma','alpha')
        result = flow.go(self.run,head)
        with patch.dict(os.environ,CODEX_THREAD_ID='thread-b'):
            with self.assertRaises(ValueError):
                flow.integrate(self.run,head,result['result_hash'])
            with self.assertRaises(ValueError):
                flow.finish(self.run,head,result['result_hash'],'anchor')
        self.assertFalse((self.run/'testing.json').exists())
        self.assertFalse((self.run/'finished.json').exists())

    def test_old_plan_does_not_revive_after_reselection(self):
        self.select('alpha')
        head = flow.ready(self.plan,self.run)['head']
        self.select('beta')
        self.select('alpha')
        with self.assertRaises(ValueError):
            flow.go(self.run,head)

    def test_replacement_does_not_open_scope(self):
        self.select('alpha')
        (self.root/'alpha').rename(self.root/'old')
        (self.root/'alpha').mkdir()
        with self.assertRaises(ValueError):
            scope.active()

    def test_scope_block_before_read_or_call(self):
        self.select('beta')
        for project in (self.root,self.root/'alpha'):
            with self.assertRaises(ValueError):
                flow.ready(dict(self.plan,root=str(project)),self.run)
        self.assertFalse(Fixture.decisions)

    def test_clear_is_local(self):
        self.select('alpha')
        with patch.dict(os.environ,CODEX_THREAD_ID='thread-b'):
            self.select('beta')
            scope.configure('clear-scope',[str(self.root)])
            self.assertIsNone(scope.active())
        self.assertEqual(scope.active()['folders'],['alpha'])

    def test_no_identity_cannot_create_shared_selection(self):
        with patch.dict(os.environ,CODEX_THREAD_ID='',CCC_SESSION_ID=''):
            with self.assertRaises(ValueError):
                self.select('beta')

    def test_plan_titles_stay_local_and_are_bound(self):
        self.select('alpha')
        self.plan['titles']=['폴더 검사','경로 선택','A1']
        head=flow.ready(self.plan,self.run)['head']
        snap=json.loads((self.run/'plan.json').read_text())
        self.assertEqual(snap['titles'],['폴더 검사','경로 선택','첫 번째 작업',''])
        self.assertNotIn('titles',snap['plan'])
        self.assertNotIn('thread-a',json.dumps(snap))
        self.assertNotIn('workspace',json.dumps(flow.brief(snap['plan'],snap['roles'],head)))
        with patch.dict(os.environ,CCC_PUBLIC_TITLES='다른 제목|나|다|'):
            self.assertEqual(flow.bound(self.run,head)[0]['titles'],snap['titles'])

    def test_no_private_title_inference(self):
        self.assertEqual(public_labels.captions('대화|비밀.txt|검토'),['대화','코드 변경과 검증','검토',''])
        self.assertEqual(public_labels.captions(None,True,True)[3],'두 번째 조사')
