"""Installed runtime, scripted model transport, real receipts and copy checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch


def exercise(home,binary):
    os.environ.update(HOME=str(home),CCC_LIVE_SOCKET='',CODEX_THREAD_ID='test-thread')
    subprocess.run([binary,'setup'],check=True,stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'),str(scripts)]
    import flow
    import cgo_peer
    project=home/'example'
    project.mkdir()
    src=project/'test_case.py'
    initial='import unittest\nclass Example(unittest.TestCase):\n    def test_answer(self): self.assertEqual(1,1)\n'
    src.write_text(initial)
    plan=dict(mode='code',level='full',root=str(project),repair=True,
              tasks=[dict(provider='codex',question='add a check',files=[src.name])])
    run=home/'run'
    run.mkdir()
    stages=[]
    def reply(bundle,role,prompt,stop):
        stage=role['role']
        stages.append(stage)
        packet=json.loads(prompt)['input']
        result={'verdict':'pass','findings':[]}
        if stage=='work':
            assert role['provider']=='codex'
            if stages.count('work')==2:
                assert packet['findings']==['fix comparison']
                assert packet['previous']['files'][src.name]!=initial
            result={'files':{src.name:initial+'        # proposal '+str(len(stages))+'\n'}}
        if stage=='review':
            assert role['provider']=='claude'
            if stages.count('review')==1:
                result={'verdict':'revise','findings':['fix comparison']}
        return 'synthetic-'+str(len(stages)),result
    with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'invoke',reply):
        head=flow.ready(plan,run)['head']
        digest=flow.go(run,head)['result_hash']
        result=flow.integrate(run,head,digest)
        assert result['calls']==7 and not result['applied']
        flow.finish(run,head,digest,'verified')
    assert src.read_text()==initial
    assert stages==['odyssey','confirm','work','review','work','review','final']
    frame=json.loads((run/'frame.json').read_bytes())
    assert frame['calls']==frame['limit']==7
    for stage in ('review','work'):
        assert (run/(stage+'-1.json')).read_bytes()!=(run/(stage+'-1-repair.json')).read_bytes()
        assert any(r[:4]==[stage,1,1,'verified'] for r in frame['rows'])
    print('PASS one correction, fresh review, separate receipts, no apply')


if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp),Path(sys.argv[1]).resolve())
