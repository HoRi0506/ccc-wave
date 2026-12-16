"""Observe combined and split plan checks without calling external models."""
import json
import io
from contextlib import redirect_stdout
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4


def exercise(home, binary):
    os.environ.update(HOME=str(home), CODEX_HOME=str(home/'.codex'),
                      CODEX_THREAD_ID='review-comparison', CCC_LIVE_SOCKET='')
    subprocess.run([binary, 'setup'], check=True, stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'), str(scripts)]
    import assignment, cgo_peer, controller, flow

    project = home/'project'
    project.mkdir()
    src = project/'sample.py'
    src.write_text('value = 0\n')
    task = dict(id='change', kind='implement', size='small', files=[src.name],
                question='Change value to one', done='value equals one')
    plan = dict(root=str(project), mode='code', level='full', tasks=[task], repair=True)
    (project/'test_value.py').write_text('import unittest, sample\nclass Value(unittest.TestCase):\n    def test_value(self): self.assertEqual(sample.value,1)\n')
    for size in ('small', 'large'):
        task['size'] = size
        compare(home, project, src, plan, size)


def compare(home, project, src, plan, size):
    import assignment, cgo_peer, controller, flow
    approvals = ['odyssey']
    source, table = home/'input', home/'table'
    source.write_text(json.dumps(plan))
    draft = assignment.draft(plan)
    table.write_text(json.dumps(draft))
    assert draft['table']['model_calls'] == 0

    for split in (False, True):
        for reject in (False, True):
            folder = home/f'case-{size}-{split}-{reject}'
            calls, prompts = [], []

            def invoke(bundle, role, prompt, stop):
                stage = role['role']
                calls.append(stage)
                data = json.loads(prompt)['input']['assignment']
                assert data['sha256'] == draft['sha256']
                answer = dict(verdict='pass', findings=[])
                if stage in ('odyssey', 'confirm'):
                    assert data['role_id'] == 'claude-odyssey'
                    prompts.append(prompt)
                    if stage == approvals[-1] and reject:
                        answer = dict(verdict='revise', findings=['clarify inclusive bound'])
                if stage == 'work':
                    assert data['role_id'].endswith('worker')
                    answer = dict(files={src.name:'value = 1\n'})
                return uuid4().hex, answer

            with patch.object(flow, 'images', return_value=[]), patch.object(cgo_peer, 'invoke', invoke):
                cmd = 'ready-assigned' if split else 'run-assigned'
                args = [cmd, str(source), str(table), draft['sha256'], str(folder)]
                try:
                    result = controller.dispatch(args)
                    if split:
                        assert calls == ['odyssey']
                        assert result['odyssey']['next_action']=='go'
                        assert sum(result['odyssey']['assignments']['workers'].values())==1
                        assert json.loads((folder/'frame.json').read_text())['pulse']['handoff']=='ready'
                        result = controller.dispatch(['go', str(folder), result['head']])
                except ValueError as exc:
                    assert reject and f'revision required: {approvals[-1]}' in str(exc), exc
                else:
                    assert not reject and result['state'] == 'reviewed_candidates'
                    head = json.loads((folder/'approved.json').read_text())
                    flow.integrate(folder,head,result['result_hash'])
                    flow.finish(folder,head,result['result_hash'],'clear')
                    frame = json.loads((folder/'frame.json').read_text())
                    assert frame['calls'] == len(approvals)+3 and frame['limit'] == len(approvals)+5
            assert len(prompts) == len(approvals) and len(set(prompts)) == 1
            assert calls == approvals + ([] if reject else ['work', 'review', 'final'])
            assert (folder/'work-1.json').exists() == (not reject)
            assert src.read_text() == 'value = 0\n'
            print('PASS', size, cmd, 'rejected' if reject else 'verified')

    folder = home/f'revise-{size}'
    calls.clear()
    with patch.object(flow, 'images', return_value=[]), patch.object(cgo_peer, 'invoke', invoke):
        output = io.StringIO()
        with redirect_stdout(output):
            assert controller.main(['ready-assigned', str(source), str(table),
                                    draft['sha256'], str(folder)]) == 1
        result = json.loads(output.getvalue())
        assert result['state']=='revise' and not (folder/'approved.json').exists()
        assert result['odyssey']['findings']==['clarify inclusive bound']
        assert result['odyssey']['next_action']=='replan-ready-assigned'
        assert json.loads((folder/'frame.json').read_text())['pulse']['handoff']=='revise'
        reject = False
        plan['tasks'][0]['question'] += ' Include the bound.'
        source.write_text(json.dumps(plan))
        draft = assignment.draft(plan)
        table.write_text(json.dumps(draft))
        result = controller.dispatch(['replan-ready-assigned',str(source),str(table),
                                      draft['sha256'],str(folder)])
        assert result['odyssey']['revision']==2 and result['odyssey']['verdict']=='pass'
        assert calls==['odyssey','odyssey']
        controller.dispatch(['go',result['run'],result['head']])
        assert calls==['odyssey','odyssey','work','review']
        print('PASS revision',size)

    if size != 'small':
        return
    for cause in ('source','session','confirm'):
        folder = home/cause
        calls.clear()
        reject = False
        with patch.object(flow, 'images', return_value=[]), patch.object(cgo_peer, 'invoke', invoke):
            head = controller.dispatch(['ready-assigned', str(source), str(table),
                                        draft['sha256'], str(folder)])['head']
            if cause == 'source':
                src.write_text('value = 3\n')
            elif cause == 'session':
                next((folder/'sessions').iterdir()).unlink()
            else:
                (folder/'confirm-0.json').write_text('{}')
            try:
                flow.go(folder,head)
            except (ValueError,OSError):
                assert calls == ['odyssey'] and not (folder/'reserved.json').exists()
            else:
                raise AssertionError(cause)
            src.write_text('value = 0\n')
            print('PASS blocked', cause)


if __name__ == '__main__':
    os.umask(0o077)
    with TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp), Path(sys.argv[1]).resolve())
