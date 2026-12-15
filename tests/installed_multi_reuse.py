"""Deterministic provider failure, replan and verification on an installed CCC runtime."""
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
    sys.path[:0] = [str(scripts/'wave'),str(scripts)]
    import assignment, controller, flow, cgo_peer
    from plan import load
    root = home/'project'
    root.mkdir()
    for count in (3, 4, 8):
        for case in ('retry','drift','tamper'):
            tasks = []
            for i in range(1, count+1):
                name = 'test_value.py' if i==count else f'item{i}.py'
                (root/name).write_text('# stub\n')
                tasks.append(dict(id=f'item{i}',kind='tests' if i==count else 'implement',
                                  size='small',question='set value',done='verified',files=[name],
                                  depends_on=[] if i==1 else [f'item{i-1}']))
            plan = dict(mode='code',root=str(root),level='full',repair=True,tasks=tasks,
                        titles=['개발','실패 복구']+[f'작업 {i}' for i in range(count)])
            folder = home/f'run-{count}-{case}'
            calls = []
            failure = min(3,count)
            retry = False

            def invoke(bundle, role, prompt, stop):
                stage,i = role['role'],int(role['task_id'])
                calls.append((stage,i))
                data = json.loads(prompt)['input']
                reply = dict(verdict='pass',findings=[])
                if stage=='work':
                    if not retry and i==failure:
                        raise ValueError('fixture failure')
                    if i>1:
                        files = data['task']['reviewed_inputs'][f'item{i-1}']['files']
                        assert files=={f'item{i-1}.py':'value = 42\n'}
                    text = 'value = 42\n'
                    if i==2 and calls.count((stage,i))==1:
                        text = "value = 41\n"
                    if i==count:
                        text += 'import unittest\nclass Tests(unittest.TestCase):\n    def test_answer(self): self.assertEqual(value,42)\n'
                    reply = dict(files={tasks[i-1]['files'][0]:text})
                if stage=='review' and i==2 and not retry and calls.count((stage,i))==1:
                    reply = dict(verdict='revise',findings=['clarify'])
                return uuid4().hex,reply

            def ready(action):
                source,table = home/'input',home/'table'
                source.write_text(json.dumps(plan))
                draft = assignment.draft(plan)
                table.write_text(json.dumps(draft))
                return controller.dispatch([action,str(source),str(table),draft['sha256'],str(folder)])

            with patch.object(flow,'images',return_value=[]), patch.object(cgo_peer,'invoke',invoke):
                head = ready('ready-assigned')['head']
                try:
                    flow.go(folder,head)
                except ValueError as exc:
                    assert 'fixture failure' in str(exc),exc
                else:
                    raise AssertionError('failure not detected')
                retry = True
                calls.clear()
                tasks[0 if case=='drift' else failure-1]['question'] = 'set value to 42'
                approval = ready('replan-ready-assigned')
                if case=='drift':
                    assert 'reused_lanes' not in approval
                    continue
                assert approval['reused_lanes']==[1,2]
                current = Path(approval['run'])
                head = approval['head']
                if case=='tamper':
                    path = folder/'review-2-repair.json'
                    path.write_text(json.dumps(dict(load(path),request='0'*64)))
                    try:
                        flow.go(current,head)
                    except ValueError:
                        continue
                    raise AssertionError('tampered review reused')
                result = flow.go(current,head)
                assert result['reused_lanes']==[1,2]
                sha = result['result_hash']
                flow.integrate(current,head,sha)
                flow.finish(current,head,sha,'clear')
                assert [i for stage,i in calls if stage=='work']==list(range(3,count+1))
                assert [i for stage,i in calls if stage=='final']==list(range(1,count+1))
                pulse = load(current/'frame.json')['pulse']
                assert pulse['tests_passed']==1
                assert pulse['audit']=='pass' and pulse['carried']==[1,2]+[0]*(count-2)
    print('PASS graph retries, dependent corrected carry, drift and tamper (3/4/8)')


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp),sys.argv[1])
