"""Verify retry explanations against actual snapshot nesting and event states."""
import json
import tempfile
import unittest
from pathlib import Path

from plan import digest
from public_labels import valid_brief
from retry_labels import decorate


class RetryDisplay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = Path(tmp.name).resolve()
        self.folder = self.history/'revision-2'
        self.folder.mkdir()
        tasks = [{'id': x, 'question': 'private prompt'} for x in ('one', 'two', 'three')]
        self.old = dict(plan={'mode':'code'}, assignment={'source':{'tasks':tasks}})
        self.snap = dict(json.loads(json.dumps(self.old)), previous_head=digest(self.old), revision=2)
        self.snap['plan']['locale'] = 'ko'
        self.labels = ['로그인 수정', '결제 검증', '테스트 추가']
        self.rows = [['odyssey',0,0,'verified'], ['work',1,0,'verified'],
                     ['review',1,0,'verified'], ['work',2,0,'verified'],
                     ['review',2,0,'revise'], ['work',3,0,'pending'], ['result',0,0,'anchor']]
        self.write()

    def write(self):
        (self.history/'plan.json').write_text(json.dumps(self.old))
        (self.history/'frame.json').write_text(json.dumps(dict(rows=self.rows, revision=1)))

    def show(self):
        labels = decorate(self.folder,self.history,self.snap,self.labels.copy())
        self.assertTrue(all(valid_brief(item) for item in labels))
        self.assertNotIn('private',str(labels))
        return labels

    def test_mixed(self):
        self.snap['assignment']['carry'] = {'lanes':[1], 'repaired_lanes':[]}
        labels = self.show()
        self.assertIn('재사용', labels[0])
        self.assertNotEqual(labels[1],self.labels[1])
        self.assertNotEqual(labels[2],self.labels[2])
        self.assertNotEqual(labels[1].split()[0:2],labels[2].split()[0:2])

    def test_scope_and_untrusted_history(self):
        self.snap['assignment']['source']['tasks'][1]['depends_on'] = ['one']
        self.assertNotEqual(self.show(),self.labels)
        self.snap['previous_head'] = '0'*64
        self.assertEqual(self.show(),self.labels)
        (self.history/'frame.json').unlink()
        self.assertEqual(self.show(),self.labels)

    def test_plan_only(self):
        self.rows = [['odyssey',0,0,'revise'], ['result',0,0,'anchor']]
        self.write()
        self.assertNotEqual(self.show(),self.labels)

    def test_relative_history(self):
        import os
        with tempfile.TemporaryDirectory(dir=self.history.parent) as other:
            before = Path.cwd()
            try:
                os.chdir(other)
                relative = Path(os.path.relpath(self.history))
                labels = decorate(relative/'revision-2',relative,self.snap,self.labels.copy())
                self.assertEqual(labels,self.show())
                self.assertNotEqual(labels,self.labels)
            finally:
                os.chdir(before)

    def test_locales_and_brief_limits(self):
        self.snap['assignment']['carry'] = {'lane':1}
        self.labels = [None,'가'*48,None]
        for lang, word in [('en','reuse'),('ko','재사용'),('ja','再利用')]:
            with self.subTest(lang=lang):
                self.snap['plan']['locale'] = lang
                labels = self.show()
                self.assertIn(word, labels[0].lower())
                self.assertNotIn('가',labels[1])
                self.assertTrue(labels[2])

    def test_missing_evidence(self):
        for name in ('frame.json','plan.json'):
            self.write()
            (self.history/name).write_text('invalid')
            self.assertEqual(self.show(),self.labels)
