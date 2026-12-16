import unittest
from commit_subject import compose, validate

class SubjectTests(unittest.TestCase):
    def test_roundtrip(self):
        for s in ('health device 전송 전 최신 상태를 받아올 수 있도록 수정','Refresh state before sending','送信前に状態を更新','恢复会话','Corriger les données','استئناف الجلسة','🚀 ship','v2: keep  spaces','Cafe\u0301','修正','123'):
            self.assertEqual(compose('fix',s),'fix: '+s)
            self.assertEqual(validate('feat: '+s),'feat: '+s)
    def test_type(self):
        for kind in 'fix feat refactor docs test chore perf build ci style revert'.split():
            self.assertEqual(compose(kind,'Session'), kind+': Session')
    def test_reject(self):
        for v in [None,123,'fix: ', 'fix:  text','fix: text ', 'fix: text\n', 'FIX: text','fix(x): 수정','fix: text\u200b','fix: text\tmid','fix:  ', 'foo: text','fix:text']:
            with self.assertRaises(ValueError): validate(v)
        for a,b in [('feat',''),('fix',' text'),('fix',None),([], 'text')]:
            with self.assertRaises(ValueError): compose(a,b)

    def test_commands(self):
        import contextlib
        import io
        import json
        import controller
        title = 'fix: health device 전송 전 최신 상태를 받아올 수 있도록 수정'
        for args in (['commit-subject', *title.split(': ', 1)], ['check-commit', title]):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(controller.main(args), 0)
            self.assertEqual(json.loads(out.getvalue()), dict(subject=title, model_calls=0))
        for args in (['commit-subject','bug','수정'], ['check-commit','fix: '], ['commit-subject']):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(controller.main(args), 1)
            self.assertEqual(json.loads(out.getvalue())['state'], 'anchor')
