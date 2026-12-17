"""Path and reservation invariants for planned new files."""
import tempfile
import unittest
from pathlib import Path

from file_claim import claim
from plan import prepare


class Creation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root/'existing.py').write_text('x = 1\n')
        (self.root/'linked').symlink_to(self.root, target_is_directory=True)

    def plan(self, names):
        return dict(mode='code', level='full', root=str(self.root), tasks=[
            dict(provider='codex', files=names, create=names, question='Add modules')])

    def test_absence_and_containment(self):
        for names in [['existing.py'], ['../a.py'], ['/tmp/a.py'], ['linked/b.py'],
                      ['.git/foo.py'], ['a.py/b.py','a.py'], ['A/x.py','a/y.py'],
                      ['foo.py','FOO.py'],['.env'],['x//y.py'],['x.py','x.py']]:
            with self.subTest(names=names), self.assertRaises(ValueError):
                prepare(self.plan(names))

    def test_reject_unknown_target(self):
        plan = self.plan(['src/a.py'])
        plan['tasks'][0]['create'] = ['outside.py']
        with self.assertRaises(ValueError):
            prepare(plan)

    def test_claim_does_not_create(self):
        plan = self.plan(['src/module.py'])
        self.assertEqual(prepare(plan)[1], {'src/module.py':''})
        with claim(plan,'go'):
            with self.assertRaises(ValueError), claim(plan,'integration'):
                self.fail('overlap')
        self.assertFalse((self.root/'src').exists())
        (self.root/'src').mkdir()
        (self.root/'src/module.py').write_text('other')
        with self.assertRaises(ValueError), claim(plan,'integration'):
            self.fail('existing file')


    def test_malformed_research(self):
        for level in [None, 'light', 'selective']:
            plan = dict(mode='research', repair=True, sources=[], tasks=[])
            if level:
                plan['level'] = level
            with self.assertRaises(ValueError):
                prepare(plan)

    def test_legacy_case_sensitive_files(self):
        first = self.root/'first.py'
        second = self.root/'FIRST.py'
        first.write_text('x = 1')
        if second.exists():
            self.skipTest('case-insensitive filesystem')
        second.write_text('x = 2')
        plan = self.plan([first.name, second.name])
        del plan['tasks'][0]['create']
        self.assertEqual(len(prepare(plan)[1]), 2)
