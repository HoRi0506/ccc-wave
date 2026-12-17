"""Isolated installed runtime with scripted peers and real staging and verification."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4


def reject(call):
    try:
        call()
    except (ValueError, OSError):
        return
    raise AssertionError('unexpected success')


def research(home, flow, cgo_peer):
    source = dict(url='https://example.org/research', locator='1', checked='2026-01-01',
                  published=None, excerpt='one and two')
    tasks = [dict(question=str(i), provider=p) for i,p in enumerate(('codex','claude'),1)]
    plan = dict(mode='research', level='full', sources=[source], tasks=tasks, repair=True)
    for case in ('format', 'revise', 'exhaust', 'citation'):
        calls = []
        folder = home / case
        folder.mkdir(mode=0o700)

        def invoke(bundle, role, prompt, stopped):
            stage = role['role']
            lane = int(role['task_id'])
            calls.append((stage,lane))
            answer = dict(verdict='pass', findings=[])
            if stage == 'work':
                claim = dict(key='item'+str(lane),value='one',conditions={},
                             **{k:v for k,v in source.items() if k!='excerpt'})
                if lane == 2:
                    if case=='format' and calls.count(('work',2))==1:
                        claim['conditions']={'scope':'plain'}
                    if case=='citation':
                        claim['url']='https://example.org/wrong'
                answer=dict(question=str(lane),claims=[claim],limitations=[])
            if stage=='review' and lane==2 and (case=='exhaust' or
                    (case=='revise' and calls.count(('review',2))==1)):
                answer=dict(verdict='revise',findings=['Review supported conclusion only'])
            return str(uuid4()),answer

        with patch.object(cgo_peer,'invoke',invoke):
            head=flow.ready(plan,folder)['head']
            if case in ('citation','exhaust'):
                reject(lambda:flow.go(folder,head))
                assert not (folder/'result.json').exists()
                assert calls.count(('work',2))==(1 if case=='citation' else 2),calls
            else:
                key=flow.go(folder,head)['result_hash']
                assert flow.finish(folder,head,key,'clear')['state']=='verified'
                assert calls.count(('work',1))==calls.count(('review',1))==1,calls
                assert calls.count(('work',2))==2 and (folder/'work-2-repair.json').exists()
                assert (folder/'review-2-repair.json').exists()
        print('PASS research',case)


def application(home, flow, cgo_peer):
    import controller, checks, assignment
    for case in ('success','failure','drift','tamper','conflict','link','stop','interrupted','busy','stop_during_check','real_failure','empty_collision'):
        root=home/('project-'+case)
        root.mkdir()
        run=home/('run-'+case)
        run.mkdir(mode=0o700)
        src=root/'main.py'
        src.write_text('answer = 1\n')
        src.chmod(0o640)
        (root/'test_value.py').write_text(
            'import unittest\nfrom main import answer\nclass Check(unittest.TestCase):\n'
            '    def test_value(self): self.assertEqual(answer, 2)\n')
        new='pkg/nested/value.py'
        proposal={'main.py':'from pkg.nested.value import answer\n',new:'answer = 2\n'}
        task=dict(id='feature',provider='codex',kind='implement',size='small',skills='auto',
                  files=list(proposal),create=[new],question='Add module',done='The answer is two')
        plan=dict(mode='code',level='full',root=str(root),tasks=[task],repair=True)

        def invoke(bundle, role, prompt, stopped):
            result=dict(verdict='pass',findings=[])
            if role['role']=='work':
                result=dict(files=proposal)
            return str(uuid4()),result

        with patch.object(cgo_peer,'invoke',invoke):
            draft=assignment.draft(plan)
            head=flow.ready(plan,run,assignment=(draft,draft['sha256']))['head']
            key=flow.go(run,head)['result_hash']
            assert flow.integrate(run,head,key)['state']=='verified_integration'
            apply=lambda:controller.dispatch(['apply-trusted',str(run),head,key])
            assert not (root/'pkg').exists()
            reject(apply)
            flow.finish(run,head,key,'clear')
            reject(lambda:controller.dispatch(['apply-trusted',str(run),head,'0'*64]))
            if case=='drift':
                src.write_text('answer = 7\n')
            if case=='tamper':
                (run/'final-1.json').write_text('{}')
            if case=='link':
                (root/'pkg').symlink_to(home,target_is_directory=True)
            if case=='stop':
                (run/'STOP').touch()
            if case=='interrupted':
                (run/'interrupted.json').write_text('{}')
            if case=='busy':
                import runner_state
                (run/runner_state.MARKER).write_text('{"pid":1}')
            if case=='empty_collision':
                (root/new).parent.mkdir(parents=True)
                (root/new).touch()
                reject(apply)
                assert (root/new).read_bytes()==b'' and src.read_text()=='answer = 1\n'
            elif case=='real_failure':
                (root/'test_value.py').write_text('import unittest\nclass Check(unittest.TestCase):\n    def test_fail(self): self.fail()\n')
                reject(apply)
                assert (run/'apply').is_dir()
                assert not (root/'pkg').exists() and src.read_text()=='answer = 1\n'
            elif case=='success':
                assert apply()['state']=='applied'
                assert (root/new).read_text()==proposal[new]
                assert src.read_text()==proposal[src.name] and src.stat().st_mode & 0o777==0o640
                reject(apply)
            elif case in ('failure','conflict','stop_during_check'):
                def fail(*args,**kwargs):
                    assert src.read_text()==proposal[src.name] and (root/new).exists()
                    assert Path(args[0]).resolve()==root.resolve()
                    if case=='stop_during_check':
                        (run/'STOP').touch()
                        return {'state':'verified'}
                    if case=='conflict':
                        src.write_text('external edit')
                    return {'state':'sinking'}
                with patch.object(checks,'run',side_effect=fail) as test:
                    reject(apply)
                    test.assert_called_once()
                assert src.read_text()==('external edit' if case=='conflict' else 'answer = 1\n')
                assert not (root/'pkg').exists()
            else:
                reject(apply)
                assert src.read_text()==('answer = 7\n' if case=='drift' else 'answer = 1\n')
                assert not (root/new).exists()
        print('PASS application',case)


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        home=Path(tmp).resolve()
        os.environ.update(HOME=str(home),CCC_LIVE_SOCKET='',CODEX_THREAD_ID='trial')
        subprocess.run([sys.argv[1],'setup'],check=True,stdout=subprocess.DEVNULL)
        scripts=home/'Library/Application Support/CCC/wave/current/scripts'
        sys.path[:0]=[str(scripts/'wave'),str(scripts)]
        import flow,cgo_peer
        with patch.object(flow,'images',return_value=[]):
            research(home,flow,cgo_peer)
            application(home,flow,cgo_peer)
