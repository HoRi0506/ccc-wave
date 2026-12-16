"""Exercise reverse order, approval, repair, refusal and receipt replay in an isolated install."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4


def exercise(home,binary):
    os.environ.update(HOME=str(home),CCC_LIVE_SOCKET='',CODEX_THREAD_ID='demo')
    subprocess.run([binary,'setup'],check=True,stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'),str(scripts)]
    import controller, flow, cgo_peer, assignment
    from plan import digest,load
    root = home/'project'
    root.mkdir()
    for name in ('test_answer.py','answer.py'):
        (root/name).write_text('# stub\n')
    tasks = [dict(id='cases',kind='tests',size='large',question='test answer',done='passes',
                  files=['test_answer.py'],depends_on=['logic']),
             dict(id='logic',kind='implement',size='small',question='define answer',done='42',
                  files=['answer.py'])]
    plan = dict(mode='code',level='full',repair=True,root=str(root),tasks=tasks)
    source,table = home/'input',home/'table'
    source.write_text(json.dumps(plan))
    data = assignment.draft(plan)
    table.write_text(json.dumps(data))
    args = ['ready-assigned',str(source),str(table),data['sha256']]
    correct = {'answer.py':'answer = 42\n'}
    tests = 'import unittest, answer\nclass Test(unittest.TestCase):\n    def test_answer(self): self.assertEqual(answer.answer,42)\n'
    calls = []

    def invoke(bundle,role,prompt,stop):
        packet = json.loads(prompt)['input']
        stage,lane = role['role'],int(role['task_id'])
        calls.append((stage,lane))
        reply = dict(verdict='pass',findings=[])
        if lane==2 and stage=='work':
            if case=='error':
                raise ValueError('fixture failure')
            reply = dict(files=correct if ('review',2) in calls else {'answer.py':'answer = 41\n'})
        if lane==2 and stage=='review' and (case=='reject' or calls.count(('review',2))==1):
            reply = dict(verdict='revise',findings=['wrong answer'])
        if lane==1 and stage in ('work','review'):
            assert calls.count(('review',2))==2
            assert packet['task']['reviewed_inputs']=={'logic':dict(files=correct,sha256=digest(correct))}
            if stage=='work':
                reply = dict(files={'test_answer.py':tests})
        return uuid4().hex,reply

    with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'invoke',invoke):
        for case in ('reject','error','order','tamper','ok'):
            calls.clear()
            folder = home/case
            head = controller.dispatch(args+[str(folder)])['head']
            assert load(folder/'frame.json')['pulse']['precedence']==2
            if case in ('reject','error'):
                try:
                    flow.go(folder,head)
                except ValueError:
                    assert all(lane!=1 for _,lane in calls)
                    state = controller.dispatch(['status',str(folder)])
                    assert state['result']=='anchor' and state['lanes'][0]['outcome']=='held'
                    assert not (folder/'result.json').exists()
                    continue
                raise AssertionError('unexpected downstream work')
            sha = flow.go(folder,head)['result_hash']
            if case=='tamper':
                path = folder/'work-1.json'
                path.write_text(json.dumps(dict(load(path),request='0'*64)))
            if case=='order':
                for name,ordinal in [('review-2-repair',7),('work-1',6)]:
                    path = folder/(name+'.json')
                    path.write_text(json.dumps(dict(load(path),ordinal=ordinal)))
            if case in ('order','tamper'):
                try:
                    flow.integrate(folder,head,sha)
                except ValueError as exc:
                    assert 'execution mismatch' in str(exc)
                    continue
                raise AssertionError('accepted reordered handoff')
            flow.integrate(folder,head,sha)
            flow.finish(folder,head,sha,'clear')
            assert (root/'answer.py').read_text()=='# stub\n'
    print('PASS reverse dependency, repair, failure isolation, receipt order, final checks')


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp),sys.argv[1])
