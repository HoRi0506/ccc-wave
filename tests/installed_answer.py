"""Malformed worker text in either provider, with real frame decoding and receipts."""
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4


def scenario(home, provider):
    import cgo_peer, flow
    root = home/provider
    root.mkdir()
    src = root/'test_value.py'
    src.write_text('import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): pass\n')
    other = root/'other.py'
    other.write_text('value = 0\n')
    plan = dict(mode='code', level='full', root=str(root), repair=True, tasks=[
        dict(provider=provider, question='add check', files=[src.name]),
        dict(provider='codex' if provider=='claude' else 'claude',
             question='set value', files=[other.name])])
    folder = home/('run-'+provider)
    folder.mkdir()
    attempts = []

    def execute(argv, prompt, *args, **kwargs):
        data = json.loads(prompt)['input']
        answer = json.dumps(dict(verdict='pass', findings=[]))
        if 'sources' in data and 'candidate' not in data and 'proposal' not in data:
            files = data['sources']
            path = next(iter(files))
            attempts.append(path)
            if path == src.name and attempts.count(path)==1:
                answer = '{"private-broken'
            else:
                assert 'private-broken' not in prompt
                assert bool(data.get('format_retry')) == (path == src.name)
                answer = json.dumps(dict(files={path:files[path]+'# updated\n'}))
        if argv[1]=='exec':
            frames = [dict(type='thread.started',thread_id=str(uuid4())),
                      dict(type='turn.started'),
                      dict(type='item.completed',item=dict(type='agent_message',text=answer)),
                      dict(type='turn.completed')]
            return b'\n'.join(json.dumps(f).encode() for f in frames)
        return json.dumps(dict(type='result',subtype='success',is_error=False,
            session_id=argv[argv.index('--session-id')+1],modelUsage={cgo_peer.REVIEWER:{}},
            num_turns=1,result=answer)).encode()

    with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'execute',execute), \
            patch.object(cgo_peer,'executable',return_value='stub'):
        head=flow.ready(plan,folder)['head']
        sha=flow.go(folder,head)['result_hash']
        assert attempts.count(src.name)==2 and attempts.count(other.name)==1
        assert json.loads((folder/'work-1.json').read_bytes())['reply']=={'format_error':'answer_json'}
        flow.integrate(folder,head,sha)
        assert flow.finish(folder,head,sha,'clear')['state']=='verified'
        assert json.loads((folder/'frame.json').read_bytes())['pulse']['audit']=='pass'
        assert not any(b'private-broken' in p.read_bytes() for p in folder.rglob('*.json'))
        print('PASS malformed',provider,'one lane repaired, sibling kept, fresh audit')


if __name__=='__main__':
    os.umask(0o077)
    with TemporaryDirectory(dir='/private/tmp') as d:
        home=Path(d)
        os.environ.update(HOME=d,CCC_LIVE_SOCKET='',CODEX_THREAD_ID='answer-repair')
        subprocess.run([sys.argv[1],'setup'],check=True,stdout=subprocess.DEVNULL)
        scripts=home/'Library/Application Support/CCC/wave/current/scripts'
        sys.path[:0]=[str(scripts/'wave'),str(scripts)]
        for provider in ('codex','claude'):
            scenario(home, provider)
