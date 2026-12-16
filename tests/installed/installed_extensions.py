"""Exercise concurrent additions against the installed, isolated SSE server."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4


def frames(url):
    address = urlsplit(url)
    client = HTTPConnection('127.0.0.1', address.port, timeout=5)
    try:
        client.request('GET', '/events', headers={'Authorization':'Bearer '+address.fragment})
        with client.getresponse() as response:
            data = next(json.loads(s[6:]) for s in response if s.startswith(b'data: '))
            return [item['frame'] for item in data['entries']]
    finally:
        client.close()


def exercise(home, root, url):
    os.environ.update(CCC_LIVE_SOCKET=str(home/'events'), CODEX_THREAD_ID='parallel')
    sys.path[:0] = [str(root/'scripts/wave'), str(root/'scripts')]
    import assignment, controller, cgo_peer, dashboard, flow
    project = home/'project'
    project.mkdir()
    for name in ('first','second','third'):
        (project/(name+'.py')).write_text('x=1\n')
    (project/'test_values.py').write_text(
        'import unittest, first, second, third\nclass Check(unittest.TestCase):\n'
        '    def test_values(self): self.assertIn(first.x+second.x+third.x, (4,6))\n')
    parent = home/'request'
    entered, resume = Event(), Event()

    def submit(name, initial=False):
        task = dict(id=name, kind='implement', size='small', files=[name+'.py'],
                    question='Change x to two', done='x equals two')
        plan = dict(root=str(project), mode='code', level='full', tasks=[task])
        table = assignment.draft(plan)
        src, draft = home/(name+'.json'), home/(name+'.table')
        src.write_text(json.dumps(plan))
        draft.write_text(json.dumps(table))
        return controller.dispatch(['run-assigned' if initial else 'extend-assigned',
                                    str(src), str(draft), table['sha256'], str(parent)])

    def invoke(bundle, role, prompt, stop):
        if role['role'] != 'work':
            return uuid4().hex, dict(verdict='pass', findings=[])
        name, = json.loads(prompt)['input']['sources']
        if name == 'first.py':
            entered.set()
            assert resume.wait(20)
        elif name == 'second.py':
            pair = frames(url)
            assert len(pair) == 2 and all(any(r[0]=='work' and r[3]=='running'
                                             for r in f['rows']) for f in pair)
            first = next(f for f in pair if 'parent' not in f['pulse'])
            assert any(f['pulse'].get('parent') == [first['id'],1] for f in pair)
        return uuid4().hex, dict(files={name:'x=2\n'})

    def reject(fn):
        try:
            fn()
        except ValueError:
            return
        raise AssertionError('unexpected admission')

    def integrate(result):
        args = Path(result.get('run',parent)), result['head'], result['result_hash']
        flow.integrate(*args)
        return lambda: flow.finish(*args,'clear')

    viewer = (url, str(home/'events'))
    with patch.object(flow,'images',return_value=[]), patch.object(cgo_peer,'invoke',invoke), \
            patch.object(dashboard,'shared_viewer',return_value=viewer), ThreadPoolExecutor(1) as pool:
        future = pool.submit(submit, 'first', True)
        try:
            assert entered.wait(10)
            reject(lambda: submit('first'))
            with patch.dict(os.environ,CODEX_THREAD_ID='another'):
                reject(lambda: submit('second'))
            additional = submit('second')
            reject(lambda: submit('third'))
        finally:
            resume.set()
        first = integrate(future.result())
        reject(first)
        assert integrate(additional)()['delivery']=='confirmed'
        assert integrate(submit('third'))()['delivery']=='confirmed'
        assert len(controller.dispatch(['status',str(parent)])['additions'])==2
        reject(first)
        args = ['test-additions-trusted',str(parent),future.result()['head']]
        assert controller.dispatch(args)['state']=='verified'
        with patch('checks.run',return_value=dict(state='sinking')):
            assert controller.dispatch(args)['state']=='sinking'
        reject(first)
        assert controller.dispatch(args)['state']=='verified'
        assert first()['delivery']=='confirmed'
        reject(lambda: submit('third'))
        assert len(frames(url))==3
        print('PASS parallel workers, scope and session checks, repeated additions and clear order')


if __name__ == '__main__':
    os.umask(0o077)
    with TemporaryDirectory(dir='/private/tmp') as tmp:
        home = Path(tmp)
        os.environ.update(HOME=tmp,CODEX_HOME=str(home/'.codex'))
        os.environ.pop('CCC_DASHBOARD_KEY_FILE', None)
        subprocess.run([sys.argv[1],'setup'],check=True,stdout=subprocess.DEVNULL)
        root = home/'Library/Application Support/CCC/wave/current'
        server = subprocess.Popen([root/'target/ccc-shared/ccc_dashboard',home],
                                  stdout=subprocess.PIPE,text=True)
        try:
            exercise(home,root,server.stdout.readline().strip())
        finally:
            server.terminate()
            server.wait()
