"""Crash a real executor after a parallel peer review, using isolated providers."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
from uuid import uuid4


def setup(home):
    os.environ.update(HOME=str(home), CODEX_THREAD_ID='parallel-exit', CCC_LIVE_SOCKET='')
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'), str(scripts)]


def response(stage, lane):
    reply = dict(verdict='pass', findings=[])
    if stage == 'work':
        reply = dict(files={f'item{lane}.py': f'value = {lane}\n'})
    return uuid4().hex, reply


def interrupt(home, blocked, phase):
    setup(home)
    import cgo_peer, flow, peers
    from child_watch import launch
    from plan import load
    folder = home/'run'
    event = peers.Peers.event
    started = threading.Event()
    passed = threading.Event()

    def notice(self, stage, status, lane=0, role=None):
        ordinal = event(self, stage, status, lane, role)
        if (stage, status, lane) == ('review', 'verified', 3-blocked):
            if phase == 'pending':
                import signal
                os.kill(os.getpid(), signal.SIGKILL)
            passed.set()
        return ordinal

    def invoke(bundle, role, prompt, stop):
        if phase == 'pending':
            from pending_provider import exchange
            exchange()
        stage, lane = role['role'], int(role['task_id'])
        if stage == phase and lane == blocked:
            command = [sys.executable, '-c', 'import sys; sys.stdin.buffer.read()']
            with launch(command, stdin=int(os.environ['GATE_FD']), start_new_session=True):
                started.set()
                passed.wait()
                if os.environ.get('TEST_AUTO_RECOVERY'):
                    from queue_transfer import register, orphan
                    if os.environ.get('TEST_QUEUE_TRANSFER'):
                        register(folder)
                    orphan(folder)
                    import signal
                    os.kill(os.getpid(), signal.SIGKILL)
                    signal.pause()
                os._exit(37)
        if stage == 'work' and lane != blocked and phase != 'pending':
            started.wait()
        return response(stage, lane)

    with patch.object(flow, 'images', return_value=[]), patch.object(
            cgo_peer, 'invoke', invoke), patch.object(peers.Peers, 'event', notice), \
            patch('dependencies.live_capacity', return_value=2):
        flow.go(folder, load(folder/'approved.json'))


def plan_for(root, count):
    root.mkdir()
    tasks = []
    for i in range(1, count+1):
        name = f'item{i}.py'
        (root/name).write_text('# stub\n')
        tasks.append(dict(id=f'item{i}', kind='implement', size='small', files=[name],
                          question=f'define value = {i}', done='matches index',
                          depends_on=[] if i <= 2 else ['item1', 'item2']))
    imports = ', '.join(task['id'] for task in tasks)
    values = ', '.join(task['id']+'.value' for task in tasks)
    (root/'test_all.py').write_text(
        f'import unittest, {imports}\nclass Check(unittest.TestCase):\n'
        f'    def test_all(self): self.assertEqual([{values}], list(range(1,{count+1})))\n')
    return dict(mode='code', level='full', root=str(root), repair=True, tasks=tasks,
                titles=['개발','중단 복구']+[f'작업 {i+1}' for i in range(count)])


def lookup(home, thread='parallel-exit', token=None):
    preview = home/'Library/Application Support/CCC/wave/current/scripts/ccc_preview.py'
    raw = subprocess.check_output([sys.executable, '-EsB', str(preview), 'wave',
                                   'discover', str(home/'project'), *([token] if token else [])],
                                  env=dict(os.environ, CODEX_THREAD_ID=thread))
    return json.loads(raw)


def crash_and_collect(home, blocked, phase, ready, binary):
    import controller
    from recovery import recover
    from run_events import snapshot
    folder = home/'run'
    gate, release = os.pipe()
    try:
        with os.fdopen(gate, 'rb'):
            child = subprocess.run([sys.executable, '-B', __file__, 'child', str(home), str(blocked), phase],
                                   pass_fds=(gate,), env=dict(os.environ, GATE_FD=str(gate)))
        assert child.returncode == 37
        assert snapshot(folder)['runner'] == 'interrupted'
        assert lookup(home)['candidates'][0]['state'] == 'active'
        assert lookup(home,'foreign')['state'] == 'empty'
        held = recover(folder)
        assert held['children_remaining'] and 'next_run' not in held
        assert (folder/f'review-{3-blocked}.json').is_file()
        assert (folder/f'work-{blocked}.json').exists() == (phase == 'review')
        assert not (folder/f'review-{blocked}.json').exists()
        assert not (folder/'work-3.json').exists()
        try:
            ready('replan-ready-assigned')
        except ValueError as error:
            assert 'provider still running' in str(error)
        else:
            raise AssertionError('replanned with outstanding work')
    finally:
        os.close(release)
    released = controller.dispatch(['await-children', str(folder)])
    assert not released['children_remaining'] and released['receipts'] == held['receipts']
    report = lookup(home)
    assert report['state'] == 'found' and report['selected'] == 0, report
    assert report['candidates'][0]['run'] == str(folder)
    token = report['candidates'][0]['token']
    def check(thread, code):
        data = subprocess.check_output([binary, 'wave', 'check-recovery', str(home/'project'), code],
                                       env=dict(os.environ, CODEX_THREAD_ID=thread))
        return json.loads(data)
    before = {file:file.read_bytes() for file in folder.glob('*.json')}
    first = check('parallel-exit',token)
    assert first['state']=='observed' and first['model_calls']==0,first
    assert first['summary']['revision']==1 and first['phase']=='go'
    assert check('foreign',token)['state']=='anchor'
    assert check('parallel-exit',token[:-1]+'2')['state']=='anchor'
    assert check('parallel-exit',token)==first
    assert before == {file:file.read_bytes() for file in folder.glob('*.json')}
    assert lookup(home, token=token)['state'] == 'found'
    assert lookup(home, token=token[:-1]+'2')['state'] == 'anchor'
    assert lookup(home, 'foreign', token)['state'] == 'anchor'
    assert released['next_run'] == str(folder/'revision-2')


def supervise_exit(home, blocked, phase, head):
    import ccc_preview, controller, contextlib, io
    fixture = home/'crash.py'
    fixture.write_text(
        "import os,sys\nfrom pathlib import Path\n"
        f"sys.path.insert(0,{str(Path(__file__).parent)!r})\n"
        "from installed_parallel_exit import interrupt\n"
        "gate,release=os.pipe()\nos.environ['GATE_FD']=str(gate)\n"
        f"interrupt(Path({str(home)!r}),{blocked},{phase!r})\n")
    out = io.StringIO()
    with patch.object(ccc_preview, '__file__', str(fixture)), contextlib.redirect_stdout(out):
        code = controller.main(['watch-go',str(home/'run'),head])
    result = json.loads(out.getvalue())
    if os.environ.get('TEST_QUEUE_HOLD'):
        folder = str(home/'run')
        assert code == 1 and result['state'] == 'anchor'
        hold = dict(queued=1, admitted=0, next_action='queue-clean-preview')
        assert result['addition_hold'] == controller.dispatch(['status',folder])['addition_hold'] == hold
        assert not (home/'run/revision-2').exists()
        assert 'next_run' not in controller.dispatch(['recover',folder])
        preview = controller.dispatch(['queue-clean-preview',folder])
        assert preview['positions'] == [1]
        assert controller.dispatch(['queue-clean',folder,preview['sha256']])['waiting'] == 0
        result = controller.dispatch(['recover-assigned',folder,head])
    else:
        assert code == 0, (code, result)
    assert result['recovered_from'] == 1
    return result


def exercise(home, binary, count, blocked, phase):
    setup(home)
    subprocess.run([binary, 'setup'], check=True, stdout=subprocess.DEVNULL)
    import assignment, controller, flow, cgo_peer
    from plan import load
    folder = home/'run'
    root = home/'project'
    plan = plan_for(root, count)
    if phase == 'pending':
        assert count == 2 and blocked == 2 and os.environ.get('TEST_AUTO_RECOVERY')
        plan['tasks'][1]['depends_on'] = ['item1']
    if count == 3:
        for task in plan['tasks']:
            task['skills'] = 'auto'
    from queue_transfer import fixture
    fixture(root, count)
    completed = 3-blocked
    calls = []

    def ready(action):
        source, table = home/'input', home/'table'
        source.write_text(json.dumps(plan))
        draft = assignment.draft(plan)
        table.write_text(json.dumps(draft))
        return controller.dispatch([action, str(source), str(table), draft['sha256'], str(folder)])

    def invoke(bundle, role, prompt, stop):
        if phase == 'pending':
            from pending_provider import exchange
            exchange()
        stage, lane = role['role'], int(role['task_id'])
        if os.environ.get('TEST_QUEUE_TRANSFER') and stage == 'work':
            if 'zulu.py' in json.loads(prompt)['input']['sources']:
                return uuid4().hex, dict(files={'zulu.py':'value = 1\n'})
        calls.append((stage, lane))
        if stage == 'work' and lane > 2:
            task = json.loads(prompt)['input']['task']
            if count == 3:
                assert '[implementation]' in task['question']
                assert '[test-design]' not in task['question']
            inputs = task['reviewed_inputs']
            for i in (1, 2):
                assert inputs[f'item{i}']['files'] == response('work', i)[1]['files']
        return response(stage, lane)

    with patch.object(flow, 'images', return_value=[]), patch.object(cgo_peer, 'invoke', invoke):
        old = ready('ready-assigned')
        auto = os.environ.get('TEST_AUTO_RECOVERY')
        if not auto:
            crash_and_collect(home, blocked, phase, ready, binary)
        previous = {stage: (folder/f'{stage}-{completed}.json').read_bytes()
                    for stage in ('work', 'review')} if not auto else {}
        calls.clear()
        if auto:
            revised = supervise_exit(home, blocked, phase, old['head'])
            previous = {stage:(folder/f'{stage}-{completed}.json').read_bytes()
                        for stage in ('work', 'review')}
            assert load(Path(revised['run'])/'frame.json')['pulse']['automatic_recovery']
            try:
                controller.dispatch(['recover-assigned',str(folder),old['head']])
            except ValueError:
                pass
            else:
                raise AssertionError('second recovery admitted')
        else:
            revised = ready('replan-ready-assigned')
        current = Path(revised['run'])
        assert current == folder/'revision-2' and revised['head'] != old['head']
        if count == 2:
            assert revised.get('reused_lane') == completed, revised
        else:
            assert revised.get('reused_lanes') == [completed], revised
        result = revised if auto else flow.go(current, revised['head'])
        parent_calls = calls[:]
        if revised.get('restored_queue'):
            assert calls[-2:] == [('odyssey',0),('review',1)]
            parent_calls = calls[:-2]
        # Display rows for carried work must not be new provider calls.
        for stage, raw in previous.items():
            name = f'{stage}-{completed}.json'
            assert not (current/name).exists()
            assert (folder/name).read_bytes() == raw
        files = load(current/'result.json')['files']
        assert files[f'item{completed}.py'] == json.loads(previous['work'])['reply']['files'][f'item{completed}.py']
        assert load(current/'frame.json')['id'] == load(folder/'frame.json')['id']
        args = current, revised['head'], result['result_hash']
        assert flow.integrate(*args)['state'] == 'verified_integration'
        if os.environ.get('TEST_QUEUE_TRANSFER'):
            from queue_transfer import verify
            assert revised['restored_queue'] == 2
            verify(current, revised['head'], revised['addition'])
        assert flow.finish(*args, 'clear')['state'] == 'verified'
        assert flow.finish(*args, 'clear')['replayed']
        for stage in ('work', 'review'):
            assert [i for s, i in parent_calls if s == stage] == [blocked, *range(3, count+1)], calls
        assert calls[:1] == [('odyssey', 0)], calls
        assert [i for s, i in calls if s == 'final'] == list(range(1, count+1))
        assert load(current/'frame.json')['pulse']['audit'] == 'pass'
        assert not (folder/'result.json').exists()
        assert all((root/t['files'][0]).read_text() == '# stub\n' for t in plan['tasks'])
        assert lookup(home)['state'] == 'empty'
        print(f'PASS {count} lanes, interrupted {phase}, recovered {blocked}, reused {completed}')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('requires enabled assertions')
    os.umask(0o077)
    if sys.argv[1] == 'child':
        interrupt(Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
    elif sys.argv[1] == 'case':
        with tempfile.TemporaryDirectory(dir='/tmp' if sys.platform == 'linux' else '/private/tmp') as tmp:
            exercise(Path(tmp), sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5])
    else:
        for size in (2, 3):
            for lane in (1, 2):
                for phase in ('work', 'review'):
                    subprocess.run([sys.executable, '-B', __file__, 'case', sys.argv[1],
                                    str(size), str(lane), phase], check=True)
