"""Exercise an actual dying Wave executor with isolated fake provider responses.

Run with a built CLI path. Optional --gated waits for a 'continue' line at
each checkpoint, so a soak can span a real idle period without any deadline.
--stress injects unrelated directory notifications before executor exit.
"""
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from uuid import uuid4

from recovery_assertions import check_hold
from runner_resume import complete_revision, observe_again


def setup(home):
    os.environ.update(HOME=str(home),CCC_LIVE_SOCKET='',CODEX_THREAD_ID='runner-test')
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'),str(scripts)]


def executor(home):
    setup(home)
    import cgo_peer,flow
    from plan import load
    folder = home/'run'

    def invoke(bundle,role,prompt,stop):
        if role['role']=='work':
            from child_watch import launch
            command = [sys.executable,'-c','import sys;sys.stdin.buffer.read()']
            with launch(command,stdin=int(os.environ['GATE_FD']),start_new_session=True) as provider:
                print(provider.pid,flush=True)
                assert sys.stdin.readline()=='exit\n'
                os._exit(37)
        return uuid4().hex,dict(verdict='pass',findings=[])

    with patch.object(cgo_peer,'invoke',invoke),patch.object(flow,'images',return_value=[]):
        flow.go(folder,load(folder/'approved.json'))


def checkpoint(phase, start):
    if '--gated' in sys.argv:
        print(f'gate {phase}: send continue to advance', flush=True)
        if sys.stdin.readline().strip() != 'continue':
            raise RuntimeError('missing test release')
    print(json.dumps(dict(phase=phase, seconds=round(time.monotonic()-start, 3))), flush=True)


def exercise(home,binary):
    setup(home)
    subprocess.run([binary,'setup'],check=True,stdout=subprocess.DEVNULL)
    import flow,run_events,cgo_peer,runner_state
    from plan import load
    from recovery import recover
    import transport,child_watch
    probe = home/'probe'
    probe.mkdir()
    with child_watch.tracking(probe):
        assert transport.execute(['/bin/cat'],'hello',probe)==b'hello'
    assert len(list(probe.glob('.child-*.lock')))==1 and not child_watch.outstanding(probe)
    project = home/'project'
    project.mkdir()
    (project/'stub.py').write_text('value = 0\n')
    (project/'test_stub.py').write_text(
        'import unittest, stub\nclass Check(unittest.TestCase):\n'
        '    def test_revised(self): self.assertEqual(stub.value, 1)\n')
    folder = home/'run'
    folder.mkdir(mode=0o700)
    plan = dict(mode='code',level='full',root=str(project),
                titles=['Runner','Process exit','Test changes',''],
                tasks=[dict(files=['stub.py'],question='change value',provider='codex')])
    with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'invoke',
            return_value=(uuid4().hex,dict(verdict='pass',findings=[]))):
        head = flow.ready(plan,folder)['head']
    assert run_events.snapshot(folder)['runner']=='idle'
    gate,release = os.pipe()
    child = subprocess.Popen([sys.executable,'-B',__file__,'child',str(home)],
                             pass_fds=(gate,),env=dict(os.environ,GATE_FD=str(gate)),
                             stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    watcher = paused = None
    try:
        os.close(gate)
        provider = int(child.stdout.readline())
        started = time.monotonic()
        running = run_events.snapshot(folder)
        watcher = subprocess.Popen(
            [binary, 'wave', 'await-change', str(folder), str(running['seq'])],
            stdout=subprocess.PIPE)
        # Only suspend our second observer. The worker and computer stay awake.
        paused = subprocess.Popen([binary, 'wave', 'await-runner', str(folder)],
                                  stdout=subprocess.PIPE)
        paused.send_signal(signal.SIGSTOP)
        _, status = os.waitpid(paused.pid, os.WUNTRACED)
        assert os.WIFSTOPPED(status)
        checkpoint('active', started)
        assert watcher.poll() is None
        assert run_events.snapshot(folder) == running
        assert child_watch.outstanding(folder)
        observe_again(binary, folder, running)
        assert running['runner']=='running'
        try:
            recover(folder)
        except BlockingIOError:
            pass
        else:
            raise AssertionError('reclaimed live process')
        observe = runner_state.observe

        noise = 10000 if '--stress' in sys.argv else 0

        def trigger(path,queue=None):
            nonlocal noise
            state = observe(path,queue)
            if queue and state=='running' and not child.stdin.closed:
                if noise:
                    # Only a directory event, never a new progress frame.
                    entry = path/'noise.tmp'
                    if noise % 2:
                        entry.unlink()
                    else:
                        entry.touch()
                    noise -= 1
                else:
                    child.stdin.write('exit\n')
                    child.stdin.close()
            return state

        with patch.object(run_events,'observe',trigger):
            if hasattr(select,'kqueue'):
                stopped = run_events.change(folder,running['seq'])
                assert noise == 0
                assert stopped['result']=='anchor' and not stopped['active']
            else:
                trigger(folder)
                child.stdin.write('exit\n')
                child.stdin.close()
        assert child.wait()==37
        paused.send_signal(signal.SIGCONT)
        resumed = json.loads(paused.communicate()[0])
        assert paused.returncode == 0 and resumed['runner'] == 'interrupted'
        assert resumed['children_remaining'] and not resumed['active']
        assert resumed['reason'] == 'runner_exit' and resumed['result'] == 'anchor'
        notice = json.loads(watcher.communicate()[0])
        assert watcher.returncode == 0 and notice['runner'] == 'interrupted', (watcher.returncode, notice)
        assert notice['result'] == 'anchor' and not notice['active']
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        child.stdout.close()
        if paused and paused.poll() is None:
            paused.kill()
            paused.wait()
        if watcher and watcher.poll() is None:
            watcher.kill()
            watcher.wait()
    assert run_events.snapshot(folder)['runner']=='interrupted'
    interrupted = time.monotonic()
    old = (folder/'odyssey-0.json').read_bytes()
    with patch.dict(os.environ,CODEX_THREAD_ID='other-session'):
        try:
            recover(folder)
        except ValueError:
            pass
        else:
            raise AssertionError('wrong session accepted')
    try:
        waiting = recover(folder)
        assert waiting['children_remaining'] and 'next_run' not in waiting
        checkpoint('orphan', interrupted)
        assert recover(folder) == waiting
        observe_again(binary, folder, run_events.snapshot(folder))
        assert run_events.snapshot(folder)['children_remaining']
        assert load(folder/'frame.json')['pulse']['interruption']==2
        with patch.object(flow,'images',return_value=[]):
            try:
                flow.ready(plan,folder,revised=True)
            except ValueError as exc:
                assert 'provider still running' in str(exc)
            else:
                raise AssertionError('duplicate dispatch permitted')
        import controller,exit_notice
        # Let the real provider exit only when its observer has registered.
        real_queue = select.kqueue
        class ReleaseOnWait:
            def __init__(self):
                self.queue = real_queue()
            def close(self):
                self.queue.close()
            def control(self,changes,count):
                nonlocal release
                if changes is None and release is not None:
                    os.close(release)
                    release = None
                return self.queue.control(changes,count)
        with patch.object(exit_notice.select,'kqueue',ReleaseOnWait):
            held = controller.dispatch(['await-children',str(folder)])
        assert release is None
    finally:
        if release is not None:
            os.close(release)
    check_hold(running, waiting, held)
    assert not held['children_remaining']
    assert load(folder/'frame.json')['pulse']['interruption']==1
    assert held==recover(folder) and held['reason']=='runner_exit' and not held['resumed']
    assert (folder/'odyssey-0.json').read_bytes()==old and not (folder/'result.json').exists()
    assert load(folder/'frame.json')['rows'][-1][3]=='anchor'
    try:
        flow.go(folder,head)
    except ValueError:
        pass
    else:
        raise AssertionError('old approval reused')
    with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'invoke',
            return_value=(uuid4().hex,dict(verdict='pass',findings=[]))):
        revised = flow.ready(plan,folder,revised=True)
        assert revised['head']!=head and revised['run']==held['next_run']
    complete_revision(revised, project)
    assert (folder/'odyssey-0.json').read_bytes() == old
    assert not (folder/'result.json').exists()
    print('PASS actual executor exit, wake, session isolation, recovery and fresh approval')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('runner tests require enabled assertions')
    os.umask(0o077)
    if sys.argv[1]=='child':
        executor(Path(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
            exercise(Path(tmp),sys.argv[1])
