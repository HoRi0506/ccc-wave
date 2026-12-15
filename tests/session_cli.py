"""Run the installed CLI from one directory, with two concurrent Codex thread identities."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def exercise(binary, home):
    root=home/'workspace'
    root.mkdir()
    def call(thread,*args,fail=False):
        env=dict(os.environ, HOME=str(home),CODEX_THREAD_ID=thread,CCC_SESSION_ID='shared-parent')
        proc=subprocess.run([binary,*args],cwd=root,env=env,capture_output=True,text=True)
        assert (proc.returncode!=0)==fail, (args,proc.returncode,proc.stdout[:250],proc.stderr[:200])
        if not fail and args!=('setup',):
            return json.loads(proc.stdout)
    call('a','setup')
    for name in ('alpha','beta','more','excluded'):
        folder=root/name
        folder.mkdir()
        (folder/'code.py').write_text('def answer(): return 42\n')
        (folder/'test_local.py').write_text("""import unittest
from pathlib import Path
class Test(unittest.TestCase):
    def test_only_this_project(self):
        self.assertFalse(Path("excluded").exists())
        self.assertFalse(Path("alpha").exists())
        self.assertFalse(Path("beta").exists())
""")
    (root/'excluded/test_bad.py').write_text('raise AssertionError("not selected")')
    selections={'a':['alpha','more'],'b':['beta']}
    def check(thread):
        names=selections[thread]
        return call(thread,'csetup','select',root,*names)['folders']==names
    with ThreadPoolExecutor(2) as pool:
        assert all(pool.map(check,selections))
    for thread,chosen in selections.items():
        other=root/('alpha' if thread=='b' else 'beta')
        assert call(thread,'csetup','scope')['folders']==chosen
        assert sorted(call(thread,'wave','scan',root))==chosen
        assert sorted(call(thread,'csetup')['projects'])==chosen
        assert call(thread,'wave','checks',root/chosen[0],'code.py')['state']=='verified'
        for outside in (other,root/'excluded'):
            call(thread,'csetup','tools',outside,fail=True)
            call(thread,'wave','scan',outside,fail=True)
            call(thread,'wave','query',outside,'code.py','symbols','1','1',fail=True)
            call(thread,'wave','checks',outside,'code.py',fail=True)
        call(thread,'wave','checks',root,chosen[0]+'/code.py',fail=True)
        call(thread,'csetup','workspace',root,fail=True)
    call('a','csetup','clear-scope',root)
    assert call('b','csetup','scope')['folders']==['beta']
    print('PASS concurrent setup, same parent, disjoint scans, checks, lookup rejection and scoped clear')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(sys.argv[1]).resolve(),Path(tmp).resolve())
