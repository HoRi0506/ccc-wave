"""Installed assignment path with policy, provider substitution and repair receipts."""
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
    import controller, flow, cgo_peer, worker_policy, assignment

    project = home/'project'
    project.mkdir()
    src = project/'test_demo.py'
    original = 'import unittest\nclass T(unittest.TestCase):\n    def test_one(self): self.assertEqual(1,1)\n'
    src.write_text(original)
    task = dict(id='cases',kind='tests',size='large',question='add regression test',
                files=[src.name],done='test passes')
    plan = dict(mode='code',level='full',repair=True,root=str(project),tasks=[task])
    policy = worker_policy.defaults()
    policy['availability'] = dict(codex='unavailable',claude='ready')
    policy['allow_fallback'] = True
    policy['codex']['effort']='xhigh'
    policy['claude']['effort']='high'
    path = worker_policy.PATH
    path.write_text(json.dumps(policy))
    source,table = home/'input',home/'table'
    source.write_text(json.dumps(plan))
    data = assignment.draft(plan)
    table.write_text(json.dumps(data))
    args = ['ready-assigned',str(source),str(table),data['sha256']]
    calls = []
    def invoke(bundle,role,prompt,stop):
        packet = json.loads(prompt)['input']
        meta = packet['assignment']
        assert meta['instructions'] and meta['sha256']==data['sha256']
        calls.append((role['role'],meta['role_id'],role['effort']))
        result = dict(verdict='pass',findings=[])
        if role['role']=='work':
            assert role['provider']=='claude'
            result = dict(files={src.name:original+f'# candidate {len(calls)}\n'})
        if role['role']=='review' and len(calls)==4:
            result = dict(verdict='revise',findings=['repair'])
        return uuid4().hex,result
    with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'invoke',invoke):
        for case in ['settings','receipt','repair']:
            calls.clear()
            folder = home/case
            head = controller.dispatch(args+[str(folder)])['head']
            if case!='repair':
                if case=='settings':
                    path.write_text(json.dumps(worker_policy.defaults()))
                else:
                    (folder/'odyssey-0.json').unlink()
                try:
                    flow.go(folder,head)
                except (ValueError,OSError):
                    pass
                else:
                    raise AssertionError(case)
                assert len(calls)==1 and not (folder/'reserved.json').exists()
                path.write_text(json.dumps(policy))
                continue
            sha = flow.go(folder,head)['result_hash']
            flow.integrate(folder,head,sha)
            flow.finish(folder,head,sha,'clear')
            assert calls==[('odyssey','claude-odyssey','high'),('confirm','claude-odyssey','high'),
                           ('work','test-writer','high'),('review','codex-verifier','xhigh'),
                           ('work','test-writer','high'),('review','codex-verifier','xhigh'),
                           ('final','codex-verifier','xhigh')]
            assert src.read_text()==original
    print('PASS policy drift, missing approval, permitted backup, custom effort, repair and review')


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp),sys.argv[1])
