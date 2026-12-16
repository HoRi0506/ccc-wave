import unittest
from queue_claim import claimable

class Tests(unittest.TestCase):
    def test_claim(self):
        for mode in ('queue','resume'):
            for pending in (True,False):
                self.assertIs(claimable(mode,pending,False),pending==(mode=='resume'))
                self.assertIs(claimable(mode,pending,True),False)
    def test_bad(self):
        for args in [({},True,False),('resume',1,False),('queue',False,0),('bad',True,False)]:
            self.assertIs(claimable(*args),False)

class LeaseTests(unittest.TestCase):
    def test_exit_and_resume(self):
        import subprocess
        import sys
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from queue_lease import lease

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            ticket = 'a'*64
            code = """
import sys, json
from pathlib import Path
sys.path[:0] = json.loads(sys.argv[1])
from queue_lease import lease
guard = lease(Path(sys.argv[2]), 'a'*64, 'head', [], False)
print('ready', flush=True)
sys.stdin.read()
"""
            import json
            with subprocess.Popen([sys.executable, '-B', '-c', code, json.dumps(sys.path), tmp],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                self.assertEqual(proc.stdout.readline(), b'ready\n')
                with self.assertRaises(ValueError):
                    lease(folder, ticket, 'head', [ticket], True)
                proc.kill()
                proc.wait()
            for head, pending in [('new', [ticket]), ('head', [])]:
                with self.assertRaises(ValueError):
                    lease(folder, ticket, head, pending, True)
            with lease(folder, ticket, 'head', [ticket], True):
                with self.assertRaises(ValueError):
                    lease(folder, ticket, 'head', [ticket], True)
