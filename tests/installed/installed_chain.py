"""Exercise chained replans, corrected carry, drift and tamper on installed CCC."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4


def exercise(home, binary):
    os.environ.update(HOME=str(home), CODEX_THREAD_ID='retry-graph', CCC_LIVE_SOCKET='')
    subprocess.run([binary, 'setup'], check=True, stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'), str(scripts)]
    import assignment, controller, flow, cgo_peer
    from plan import load

    for count in (3, 4, 8):
        for case in ('retry', 'drift', 'tamper'):
            root = home/f'project-{count}-{case}'
            root.mkdir()
            tasks = []
            originals = {}
            for i in range(1, count+1):
                name = 'test_value.py' if i == count else f'item{i}.py'
                originals[name] = b'# stub\n'
                (root/name).write_bytes(originals[name])
                tasks.append(dict(id=f'item{i}', kind='tests' if i == count else 'implement',
                                  size='small', question='set value', done='verified', files=[name],
                                  depends_on=[] if i == 1 else [f'item{i-1}']))
            plan = dict(mode='code', root=str(root), level='full', repair=True, tasks=tasks,
                        titles=['개발', '실패 복구']+[f'작업 {i}' for i in range(count)])
            first = home/f'run-{count}-{case}'
            current = first
            runs = [first.resolve()]
            calls = []
            saved_runs = {}

            def invoke(bundle, role, prompt, stop):
                stage, i = role['role'], int(role['task_id'])
                calls.append((stage, i))
                data = json.loads(prompt)['input']
                reply = dict(verdict='pass', findings=[])
                if stage == 'work':
                    if i > 1:
                        files = data['task']['reviewed_inputs'][f'item{i-1}']['files']
                        assert files == {f'item{i-1}.py': 'value = 42\n'}
                    if i == 3 and revision < 3:
                        raise ValueError(f'fixture failure revision {revision}')
                    text = 'value = 42\n'
                    if revision == 1 and i == 2 and calls.count((stage, i)) == 1:
                        text = 'value = 41\n'
                    if i == count:
                        text += ('import unittest\nclass Tests(unittest.TestCase):\n'
                                 '    def test_answer(self): self.assertEqual(value,42)\n')
                    reply = dict(files={tasks[i-1]['files'][0]: text})
                if (stage == 'review' and i == 2 and revision == 1
                        and calls.count((stage, i)) == 1):
                    reply = dict(verdict='revise', findings=['clarify'])
                return uuid4().hex, reply

            def ready(action, folder):
                source, table = home/'input', home/'table'
                source.write_text(json.dumps(plan))
                draft = assignment.draft(plan)
                table.write_text(json.dumps(draft))
                return controller.dispatch([action, str(source), str(table),
                                            draft['sha256'], str(folder)])

            def assert_originals():
                for name, content in originals.items():
                    assert (root/name).read_bytes() == content, name

            def snapshot_run(folder):
                # Replans nest new runs under the first run; exclude only those exact
                # top-level revision folders when snapshotting the first run.
                skip = {'revision-2', 'revision-3'} if folder == first.resolve() else set()
                contents = {}
                for path in folder.rglob('*'):
                    relative = path.relative_to(folder)
                    if relative.parts[0] in skip or not path.is_file():
                        continue
                    contents[relative.as_posix()] = path.read_bytes()
                return contents

            def assert_saved_runs(tampered=None):
                for folder, contents in saved_runs.items():
                    expected = dict(contents)
                    if folder == first.resolve() and tampered is not None:
                        # Only the deliberate tamper may differ from the saved run.
                        expected['review-2-repair.json'] = tampered
                    assert snapshot_run(folder) == expected, folder

            with patch.object(flow, 'images', return_value=[]), patch.object(cgo_peer, 'invoke', invoke):
                head = ready('ready-assigned', current)['head']
                for revision in (1, 2, 3):
                    calls.clear()
                    drift = case == 'drift' and revision == 3
                    if revision > 1:
                        tasks[2]['question'] = f'set value to 42, revision {revision}'
                        if drift:
                            tasks[0]['question'] = 'set value to 42 explicitly'
                        approval = ready('replan-ready-assigned', current)
                        current = Path(approval['run'])
                        assert current.resolve() not in runs, 'retry folder did not advance'
                        runs.append(current.resolve())
                        head = approval['head']
                        if drift:
                            assert 'reused_lanes' not in approval
                        else:
                            assert approval['reused_lanes'] == [1, 2]
                        assert_saved_runs()
                    assert_originals()
                    if revision == 3 and case == 'tamper':
                        path = first/'review-2-repair.json'
                        path.write_text(json.dumps(dict(load(path), request='0'*64)))
                        tampered = path.read_bytes()
                        try:
                            flow.go(current, head)
                        except ValueError as exc:
                            assert 'fixture failure' not in str(exc), exc
                            dispatched = [(stage, i) for stage, i in calls
                                          if stage in ('work', 'review', 'final')]
                            assert not dispatched, dispatched
                            assert_originals()
                            assert_saved_runs(tampered)
                            break
                        raise AssertionError('tampered original review reused through chained replans')
                    if revision < 3:
                        try:
                            flow.go(current, head)
                        except ValueError as exc:
                            assert f'fixture failure revision {revision}' in str(exc), exc
                        else:
                            raise AssertionError('failure not detected')
                        if revision == 1:
                            assert calls.count(('work', 2)) == 2
                        else:
                            assert [i for stage, i in calls if stage == 'work'] == [3]
                        assert_originals()
                        assert_saved_runs()
                        saved_runs[current.resolve()] = snapshot_run(current.resolve())
                        continue
                    result = flow.go(current, head)
                    assert_originals()
                    assert_saved_runs()
                    if not drift:
                        assert result['reused_lanes'] == [1, 2]
                    expected_work = list(range(1 if drift else 3, count+1))
                    assert [i for stage, i in calls if stage == 'work'] == expected_work
                    sha = result['result_hash']
                    flow.integrate(current, head, sha)
                    flow.finish(current, head, sha, 'clear')
                    assert [i for stage, i in calls if stage == 'final'] == list(range(1, count+1))
                    pulse = load(current/'frame.json')['pulse']
                    assert pulse['tests_passed'] == 1
                    assert pulse['audit'] == 'pass'
                    if not drift:
                        assert pulse['carried'] == [1, 2]+[0]*(count-2)
    print('PASS three-plan retries, corrected carry, second-replan drift and original tamper (3/4/8)')


if __name__ == '__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp), sys.argv[1])
