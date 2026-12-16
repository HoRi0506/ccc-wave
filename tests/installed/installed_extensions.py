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


def frames(url, expected=None):
    address = urlsplit(url)
    client = HTTPConnection('127.0.0.1', address.port, timeout=5)
    try:
        client.request('GET', '/events', headers={'Authorization':'Bearer '+address.fragment})
        with client.getresponse() as response:
            for line in response:
                if not line.startswith(b'data: '):
                    continue
                entries = json.loads(line[6:])['entries']
                if expected is None:
                    return [item['frame'] for item in entries]
                if any(item.get('queue',{}).get('labels') == expected
                       and 'parent' not in item['frame']['pulse'] for item in entries):
                    return True
            raise AssertionError('missing queue update')
    finally:
        client.close()


def exercise(home, root, url):
    os.environ.update(CCC_LIVE_SOCKET=str(home/'events'), CODEX_THREAD_ID='parallel')
    sys.path[:0] = [str(root/'scripts/wave'), str(root/'scripts')]
    import assignment, controller, cgo_peer, dashboard, flow
    project = home/'project'
    project.mkdir()
    for name in ('first','second','third','fourth','fifth'):
        (project/(name+'.py')).write_text('x=1\n')
    (project/'test_values.py').write_text(
        'import unittest, first, second, third, fourth, fifth\nclass Check(unittest.TestCase):\n'
        '    def test_values(self): self.assertIn(first.x+second.x+third.x+fourth.x, (5,8))\n    def test_cancel(self): self.assertEqual(fifth.x,1)\n')
    parent = home/'request'
    entered, resume = Event(), Event()

    def submit(name, initial=False, queued=False, prepare_only=False):
        task = dict(id=name, kind='implement', size='small', files=[name+'.py'],
                    question='Change x to two', done='x equals two')
        plan = dict(root=str(project), mode='code', level='full', tasks=[task],
                    titles=['Test Session','Parallel Test','Task '+name,''])
        table = assignment.draft(plan)
        src, draft = home/(name+'.json'), home/(name+'.table')
        src.write_text(json.dumps(plan))
        draft.write_text(json.dumps(table))
        if prepare_only:
            return [str(src), str(draft), table['sha256'], str(parent)]
        return controller.dispatch(['run-assigned' if initial else ('queue-assigned' if queued else 'extend-assigned'),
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

    from contextlib import contextmanager

    @contextmanager
    def release_on_failure():
        try:
            yield
        except BaseException:
            (parent/'STOP').touch()
            raise

    viewer = (url, str(home/'events'))
    with patch.object(flow,'images',return_value=[]), patch.object(cgo_peer,'invoke',invoke), \
            patch.object(dashboard,'shared_viewer',return_value=viewer), ThreadPoolExecutor(4) as pool:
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
        import addition_queue
        from queue import Queue
        import queue_supervisor
        spawned = Queue()
        launch = subprocess.Popen

        def capture(args, **kwargs):
            process = launch(args, **kwargs)
            if any(str(arg).endswith('/queue_waiter.py') for arg in args):
                spawned.put(process)
            return process

        arrivals = Queue()
        store = addition_queue.store

        def notify(*args):
            store(*args)
            arrivals.put(list(args[-1]))

        def enqueue(name, expected):
            future = pool.submit(submit, name, False, True)
            pending = arrivals.get(timeout=10)
            assert len(pending) == expected and not future.done()
            assert controller.dispatch(['status',str(parent)])['waiting'] == pending
            return future, pending[-1]

        with patch.object(addition_queue,'store',notify), release_on_failure():
            with patch.object(queue_supervisor.subprocess, 'Popen', capture):
                third, ticket = enqueue('third', 1)
                first_waiter = spawned.get(timeout=10)
                first_waiter.kill()
                replacement = spawned.get(timeout=10)
                assert replacement.pid != first_waiter.pid and not third.done()
                assert addition_queue.waiting(parent) == [ticket]
            fourth_args = submit('fourth', prepare_only=True)
            resume_args = ['resume-assigned', *fourth_args]
            from watched_queue import watched
            fourth = watched(root, fourth_args, url, pool)
            status = controller.dispatch(['status',str(parent)])
            assert status['waiting'][0] == ticket and status['queue_states'] == ['waiting']*2
            reject(lambda: controller.dispatch(resume_args))
            fifth, cancel = enqueue('fifth', 3)
            assert frames(url,['Task third','Resumed Task fourth','Task fifth'])
            other = subprocess.run([sys.executable, '-B', str(root/'scripts/ccc_preview.py'),
                                    'wave','withdraw',str(parent),cancel],
                                   env=dict(os.environ,CODEX_THREAD_ID='another'),capture_output=True)
            assert other.returncode and b'queue session changed' in other.stdout, other
            controller.dispatch(['withdraw', str(parent),cancel])
            reject(fifth.result)
            assert frames(url,['Task third','Resumed Task fourth'])
            assert not third.done() and not fourth.done()
            assert integrate(additional)()['delivery']=='confirmed'
            next_result = third.result()
            assert next_result['run'].endswith('/addition-2') and not fourth.done()
            assert frames(url,['Resumed Task fourth'])
            assert integrate(next_result)()['delivery']=='confirmed'
            final = fourth.result()
            assert frames(url,[])
            assert final['run'].endswith('/addition-3')
            assert integrate(final)()['delivery']=='confirmed'
            reject(lambda: controller.dispatch(resume_args))
            reject(lambda: controller.dispatch(['queue-assigned', *fourth_args]))
        state = controller.dispatch(['status',str(parent)])
        assert len(state['additions'])==3 and not state['waiting']
        from recovery import addition_hold
        assert addition_hold(parent) == dict(admitted=3, queued=0, next_action='verify_additions')
        reject(first)
        args = ['test-additions-trusted',str(parent),future.result()['head']]
        preview = ['preview-additions', *args[1:]]
        pin = controller.dispatch(preview)['sha256']
        reject(lambda: controller.dispatch(args + ['0'*64]))
        args.append(pin)
        test = project/'test_values.py'
        original = test.read_bytes()
        test.write_bytes(original + b'# changed after approval')
        with patch('checks.run', side_effect=AssertionError('unapproved tests ran')):
            reject(lambda: controller.dispatch(args))
        test.write_bytes(original)
        assert controller.dispatch(args)['state']=='verified'
        with patch('checks.run',return_value=dict(state='sinking')):
            assert controller.dispatch(args)['state']=='sinking'
        reject(first)
        assert controller.dispatch(args)['state']=='verified'
        close = ['finish-additions-trusted', *args[1:]]
        assert controller.dispatch(close)['delivery']=='confirmed'
        assert controller.dispatch(close)['replayed']
        reject(lambda: submit('third'))
        assert len(frames(url))==4
        print('PASS parallel workers, supervised owner recovery, scope and session checks, FIFO wakeup, cancellation, repeated additions and clear order')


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
