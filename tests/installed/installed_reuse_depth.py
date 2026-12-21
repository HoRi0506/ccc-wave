"""Exercise held runs and fresh approvals without invoking providers."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
from uuid import uuid4


def exercise(home,binary):
    os.environ.update(HOME=str(home),CCC_LIVE_SOCKET='',CODEX_THREAD_ID='demo')
    subprocess.run([binary,'setup'],check=True,stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'),str(scripts)]
    import controller, flow, cgo_peer, assignment, peers
    from plan import load
    root = home/'project'
    root.mkdir()
    for name in ('test_answer.py','answer.py'):
        (root/name).write_text('# stub\n')
    tasks = [dict(id='cases',kind='tests',size='large',question='test answer',done='passes',
                  files=['test_answer.py']),
             dict(id='logic',kind='implement',size='small',question='define answer',done='42',
                  files=['answer.py'])]
    plan = dict(mode='code',level='full',repair=True,root=str(root),tasks=tasks)
    source,table = home/'input',home/'table'
    correct = {'answer.py':'answer = 42\n'}
    tests = 'import unittest, answer\nclass Test(unittest.TestCase):\n    def test_answer(self): self.assertEqual(answer.answer,42)\n'
    calls = []
    passed = threading.Event()
    event = peers.Peers.event

    def notify(self,stage,status,lane=0,role=None):
        n = event(self,stage,status,lane,role)
        if (stage,status,lane)==('review','verified',2):
            passed.set()
        return n

    def invoke(bundle,role,prompt,stop):
        packet = json.loads(prompt)['input']
        stage,lane = role['role'],int(role['task_id'])
        calls.append((stage,lane))
        reply = dict(verdict='pass',findings=[])
        if stage=='work' and lane==2:
            reply = dict(files=correct)
            if repaired and not retry and calls.count(('work',2))==1:
                reply = {} if case=='format' else dict(files={'answer.py':'answer = 41\n'})
        if stage=='review' and lane==2 and packet['candidate']['files']!=correct:
            reply = dict(verdict='revise',findings=['expected 42'])
        if stage=='work' and lane==1:
            if not retry or hold:
                passed.wait()
                raise ValueError('fixture failure')
            if case!='parallel' or repaired:
                assert packet['task']['reviewed_inputs']['logic']['files']==correct
            reply = dict(files={'test_answer.py':tests})
        if retry and lane==0 and case!='changed':
            prior = packet['assignment']['context']['reuse']
            assert prior['lane']==2 and prior.get('repaired',False)==repaired
        return uuid4().hex,reply

    def ready(folder,action):
        source.write_text(json.dumps(plan))
        data = assignment.draft(plan)
        table.write_text(json.dumps(data))
        return controller.dispatch([action,str(source),str(table),data['sha256'],str(folder)])

    with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'invoke',invoke),patch.object(
            peers.Peers,'event',notify),patch('dependencies.live_capacity',return_value=2),patch(
            'dependencies.extra_slot',side_effect=lambda: contextlib.nullcontext(True)):
        for case in ('parallel','serial','repair','late','extra','limit'):
            repaired=case=='repair'
            retry=False
            hold=True
            passed.clear()
            tasks[0]['depends_on']=['logic'] if case!='parallel' else []
            folder=home/case
            latest=folder
            approval=ready(folder,'ready-assigned')
            for rev in range(2,6 if case=='limit' else 5):
                try:
                    flow.go(latest,approval['head'])
                except ValueError as e:
                    assert 'fixture failure' in str(e),e
                else:
                    raise AssertionError('failure not detected')
                retry=True
                calls.clear()
                if case=='extra' and rev==3:
                    (latest/'review-2.json').write_text('{}')
                    try:
                        ready(latest,'replan-ready-assigned')
                    except ValueError:
                        break
                    raise AssertionError('unexpected carried receipt')
                if rev==5:
                    case='changed'
                approval=ready(latest,'replan-ready-assigned')
                latest=Path(approval['run'])
                if rev==5:
                    assert not approval.get('reused_lane')
                    break
                assert approval.get('reused_lane')==2,(case,rev,approval)
            if case in ('extra','changed'):
                continue
            hold=False
            sha=flow.go(latest,approval['head'])['result_hash']
            assert ('work',2) not in calls
            if case=='late':
                path=folder/'review-2.json'
                path.write_text(json.dumps(dict(load(path),request='0'*64)))
                try:
                    flow.integrate(latest,approval['head'],sha)
                except ValueError:
                    continue
                raise AssertionError('ancestor review tampered')
            flow.integrate(latest,approval['head'],sha)
            flow.finish(latest,approval['head'],sha,'clear')
            assert calls[-2:]==[('final',1),('final',2)]
    print('PASS two lanes, through rev4, changed, tampered, extra, cap')
if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp),sys.argv[1])
