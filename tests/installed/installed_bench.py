"""Script provider replies, but use installed CLI modules and real platform isolation."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4


def exercise(home, binary):
    os.environ.update(HOME=str(home),CCC_LIVE_SOCKET='',CODEX_THREAD_ID='test-bench')
    subprocess.run([binary,'setup'],check=True,stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'),str(scripts)]
    import flow
    import cgo_peer
    import bench_tests
    from execution_check import check
    from plan import load, prepare

    project = home/'example'
    project.mkdir()
    tasks = []
    for mod, provider in [('left','codex'),('right','claude')]:
        (project/(mod+'.py')).write_text('answer = 0\n')
        test = 'test_'+mod+'.py'
        (project/test).write_text('import unittest\nfrom '+mod+' import answer\n'
            'class Test(unittest.TestCase):\n    def test_answer(self): self.assertEqual(answer, 2)\n')
        tasks.append(dict(provider=provider,question='set answer to 2',files=[mod+'.py'],tests=[test]))
    plan = dict(mode='code',level='full',root=str(project),repair=True,workbench=True,tasks=tasks)
    _, originals = prepare(plan)
    run = home/'run'
    run.mkdir()

    def reply(bundle, role, prompt, stop):
        packet = json.loads(prompt)['input']
        result = dict(verdict='pass',findings=[])
        if role['role']=='work':
            task = packet['task']
            assert role['provider']==task['provider']
            if 'catalog' in packet:
                assert 'sources' not in packet
                result = dict(read=packet['catalog'])
            else:
                assert set(packet['sources'])==set(task['files']+task['tests'])
                if 'previous' in packet:
                    assert packet['test_report']['outcome']=='assertion failed'
                    answer = 2
                else:
                    answer = 1
                result = dict(files={task['files'][0]:f'answer = {answer}\n'})
        if role['role']=='review':
            assert packet['test_report']['outcome']=='passed'
            assert role['provider']!=packet['task']['provider']
        return uuid4().hex,result

    with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'invoke',reply):
        head = flow.ready(plan,run)['head']
        result_hash = flow.go(run,head)['result_hash']
        result = flow.integrate(run,head,result_hash)
        assert result['calls']==11 and not result['applied']
        flow.finish(run,head,result_hash,'clear')
        assert prepare(plan)[1]==originals
        for name in ['bench-1-0.json','bench-2-1.json','explore-1.json','checks.json']:
            path = run/name
            data = path.read_bytes()
            path.write_bytes(data.replace(b'passed',b'failed').replace(b'assertion failed',b'passed')
                             .replace(b'left.py',b'right.py'))
            try:
                check(run,load(run/'plan.json'),originals,load(run/'result.json'),11)
            except ValueError:
                pass
            else:
                raise AssertionError(name)
            path.write_bytes(data)
    for expr in ['open("x","w")',f'open({str(project/"left.py")!r})',
                 'open("/etc/passwd")','__import__("socket").socket().bind(("127.0.0.1",0))']:
        body = 'import unittest\nclass Test(unittest.TestCase):\n def test_one(self): '+expr+'\n'
        assert bench_tests.run({'test_a.py':body},['test_a.py'],lambda:False)=='import or test error'
    print('PASS parallel failed tests, corrections, review, integration, original, tampering, isolation')


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/tmp' if sys.platform == 'linux' else '/private/tmp') as tmp:
        exercise(Path(tmp),sys.argv[1])
