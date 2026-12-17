import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from file_claim import claim


class Claims(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.root = Path(space.name)
        for name in ('a', 'b'):
            (self.root / name).touch()

    def plan(self, *names):
        return dict(root=str(self.root), mode='code', tasks=[dict(files=list(names))])

    def test_process_isolation_and_abrupt_exit(self):
        script = """
import sys, json, os
sys.path.insert(0,sys.argv[1])
from file_claim import claim
with claim(json.loads(sys.argv[2]),'go'):
    print('held',flush=True)
    sys.stdin.readline()
    os._exit(0)
"""
        import file_claim
        base = str(Path(file_claim.__file__).parent)
        with subprocess.Popen([sys.executable, '-B', '-c', script, base,
                               json.dumps(self.plan('b'))], text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(), 'held')
                with self.assertRaisesRegex(ValueError, 'conflict'):
                    with claim(self.plan('a', 'b'), 'integration'):
                        self.fail()
                with claim(self.plan('a'), 'go'):
                    pass
            finally:
                child.stdin.close()
        with claim(self.plan('b'), 'go'):
            pass

    def test_aliases_and_escape(self):
        os.link(self.root/'a', self.root/'alias')
        (self.root/'link').symlink_to(self.root/'b')
        for paths in [('a', 'alias'), ('link',), ('../a',), ('missing',)]:
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                with claim(self.plan(*paths), 'go'):
                    self.fail()
