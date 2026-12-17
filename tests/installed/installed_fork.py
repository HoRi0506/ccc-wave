"""Exercise installed assignments with simulated providers and real repair receipts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4


def exercise(home, binary):
    os.environ.update(HOME=str(home), CCC_LIVE_SOCKET='', CODEX_THREAD_ID='demo',
                      CCC_CODEX_REPAIR_FORK='1', CCC_CLAUDE_REPAIR_FORK='1')
    subprocess.run([binary,'setup'], check=True, stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'),str(scripts)]
    import controller, flow, cgo_peer, assignment, repair_transport, codex_fork

    project = home/'project'
    project.mkdir()
    src = project/'test_demo.py'
    original = 'import unittest\nclass T(unittest.TestCase):\n    def test_one(self): self.assertEqual(1,1)\n' + '# example\n'*500
    src.write_text(original)
    for provider,transport in [('codex',codex_fork),('claude',repair_transport)]:
        task = dict(id='cases',kind='tests',size='small',provider=provider,
                    question='add regression test',files=[src.name],done='test passes')
        plan = dict(mode='code',level='full',repair=True,root=str(project),tasks=[task])
        source,table = home/'input',home/'table'
        source.write_text(json.dumps(plan))
        data = assignment.draft(plan)
        table.write_text(json.dumps(data))
        args = ['ready-assigned',str(source),str(table),data['sha256']]
        calls = []
        first = str(uuid4())
        def review(bundle,role,prompt,stop):
            stage=role['role']
            assert stage in ('review','final','odyssey')
            if stage!='odyssey':
                assert role['provider']!=provider
            calls.append(stage)
            if stage=='review' and calls.count(stage)==1:
                return str(uuid4()),dict(verdict='revise',findings=['repair'])
            return str(uuid4()),dict(verdict='pass',findings=[])
        def worker(bundle,role,prompt,stop,cwd,parent=None):
            assert role['provider']==provider and role['role']=='work'
            calls.append('work')
            payload=json.loads(prompt)
            if calls.count('work')==1:
                assert parent is None and 'retry' not in payload
                assert payload['input']['sources'][src.name]==original
            else:
                assert parent==first and payload['input']==dict(findings=['repair'])
                assert set(payload)=={'contract','retry','reminder','input'}
            return (first if not parent else str(uuid4())),dict(files={src.name:original+f'# candidate {len(calls)}\n'})
        with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'invoke',review),patch.object(transport,'invoke',worker):
            folder=home/provider
            head=controller.dispatch(args+[str(folder)])['head']
            sha=flow.go(folder,head)['result_hash']
            flow.integrate(folder,head,sha)
            flow.finish(folder,head,sha,'clear')
            assert calls==['odyssey','work','review','work','review','final']
            assert src.read_text()==original
            print('PASS',provider,'repair fork, review, final, original preserved')


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp),sys.argv[1])
