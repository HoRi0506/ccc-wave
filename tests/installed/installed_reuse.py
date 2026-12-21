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
            if not retry:
                passed.wait()
                raise ValueError('fixture failure')
            if case=='serial' or repaired:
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
        for case in ('parallel','serial','changed','tamper','late','repair','format','alter','extra'):
            repaired = case in ('repair','format','alter','extra')
            retry = False
            passed.clear()
            tasks[0]['depends_on'] = ['logic'] if case=='serial' or repaired else []
            tasks[1]['question']='define answer'
            folder = home/case
            head = ready(folder,'ready-assigned')['head']
            try:
                flow.go(folder,head)
            except ValueError as exc:
                assert 'fixture failure' in str(exc),exc
            else:
                raise AssertionError('fixture should hold')
            calls.clear()
            retry = True
            if case=='changed':
                tasks[1]['question']='replace function'
            if case=='serial' or repaired:
                tasks[0]['question']='test answer equals 42'
            if case=='extra':
                (folder/'review-2-unknown.json').write_text('{}')
                try:
                    ready(folder,'replan-ready-assigned')
                except ValueError:
                    continue
                raise AssertionError('unexpected extra prior receipt')
            approval = ready(folder,'replan-ready-assigned')
            assert approval.get('reused_lane')==(None if case=='changed' else 2)
            current = Path(approval['run'])
            head = approval['head']
            code = load(current/'frame.json')['pulse'].get('reuse')
            assert code==(None if case=='changed' else 4 if repaired else 2)
            if case in ('tamper','late','alter'):
                if case=='late':
                    result = flow.go(current,head)
                path = folder/('review-2-repair.json' if case=='alter' else 'review-2.json')
                path.write_text(json.dumps(dict(load(path),request='0'*64)))
                try:
                    if case=='late':
                        flow.integrate(current,head,result['result_hash'])
                    else:
                        flow.go(current,head)
                except ValueError:
                    continue
                raise AssertionError('accepted prior receipt drift')
            result = flow.go(current,head)
            flow.integrate(current,head,result['result_hash'])
            flow.finish(current,head,result['result_hash'],'clear')
            expected = [1,2] if case=='changed' else [1]
            assert calls[0]==('odyssey',0)
            assert sorted(calls[1:-2])==sorted((stage,i) for i in expected
                                               for stage in ('work','review')),calls
            assert ('work',1) in calls and (('work',2) in calls)==(case=='changed')
            assert calls[-2:]==[('final',1),('final',2)]
            assert load(current/'frame.json')['pulse']['audit']=='pass'
            assert (root/'answer.py').read_text()=='# stub\n'
    print('PASS selective retry, dependency handoff, changed task, early and late tamper')


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp),sys.argv[1])
