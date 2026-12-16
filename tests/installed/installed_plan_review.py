"""Observe combined and split plan checks without calling external models."""
import json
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
    source, table = home/'input', home/'table'
    source.write_text(json.dumps(plan))
    draft = assignment.draft(plan)
    table.write_text(json.dumps(draft))
    assert draft['table']['model_calls'] == 0

    for split in (False, True):
        for reject in (False, True):
            folder = home/f'case-{split}-{reject}'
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
                    if stage == 'confirm' and reject:
                        answer = dict(verdict='revise', findings=['clarify inclusive bound'])
                if stage == 'work':
                    assert data['role_id'] == 'claude-worker'
                    answer = dict(files={src.name:'value = 1\n'})
                return uuid4().hex, answer

            with patch.object(flow, 'images', return_value=[]), patch.object(cgo_peer, 'invoke', invoke):
                cmd = 'ready-assigned' if split else 'run-assigned'
                args = [cmd, str(source), str(table), draft['sha256'], str(folder)]
                try:
                    result = controller.dispatch(args)
                    if split:
                        assert calls == ['odyssey']
                        result = controller.dispatch(['go', str(folder), result['head']])
                except ValueError as exc:
                    assert reject and 'revision required: confirm' in str(exc), exc
                else:
                    assert not reject and result['state'] == 'reviewed_candidates'
            assert len(prompts) == 2 and prompts[0] == prompts[1]
            assert calls == ['odyssey', 'confirm'] + ([] if reject else ['work', 'review'])
            assert (folder/'work-1.json').exists() == (not reject)
            assert src.read_text() == 'value = 0\n'
            print('PASS', cmd, 'second rejected' if reject else 'both passed')


if __name__ == '__main__':
    os.umask(0o077)
    with TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp), Path(sys.argv[1]).resolve())
