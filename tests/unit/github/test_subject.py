import unittest
from commit_subject import compose, validate

class SubjectTests(unittest.TestCase):
    def test_example(self):
        summary = 'health device 전송 전 최신 상태를 받아올 수 있도록 수정'
        self.assertEqual(compose('fix',summary),'fix: '+summary)
        self.assertEqual(validate('fix: '+summary),'fix: '+summary)
    def test_type(self):
        for kind in 'fix feat refactor docs test chore perf build ci style revert'.split():
            self.assertEqual(compose(kind,'세션 복구'), kind+': 세션 복구')
    def test_reject(self):
        for v in [None,123,'feat: English', 'fix:  수정','fix: 수정 ', 'fix: 수정\n', 'FIX: 수정','fix(x): 수정','fix: 문장\u200b','fix: 수정\t중','fix:  ', 'foo: 수정','fix:수정']:
            with self.assertRaises(ValueError): validate(v)
        for a,b in [('feat',''),('fix',' 수정'),('fix',None),([], '수정')]:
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
        for args in (['commit-subject','bug','수정'], ['check-commit','fix: x'], ['commit-subject']):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(controller.main(args), 1)
            self.assertEqual(json.loads(out.getvalue())['state'], 'anchor')
