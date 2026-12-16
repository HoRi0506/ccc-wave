"""Exercise installed Wave delivery with a private socket and no model calls."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from unittest.mock import patch


def check(binary, home):
    os.environ['HOME']=str(home)
    subprocess.run([binary,'setup'],check=True,stdout=subprocess.DEVNULL)
    scripts=home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0]=[str(scripts/'wave'),str(scripts)]
    import flow
    import session_scope
    import ccc_preview
    root=home/'work'
    root.mkdir()
    received=[]
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        sock.bind(str(home/'events'))
        os.environ['CCC_LIVE_SOCKET']=str(home/'events')
        os.environ['CCC_SESSION_ID']='inherited-alias'
        os.environ.pop('CCC_PUBLIC_TITLES',None)
        def approve(self,*args):
            self.event('odyssey','running',0,dict(provider='claude',effort='high'))
        for n,account in enumerate(['thread-alpha','thread-beta']):
            os.environ['CODEX_THREAD_ID']=account
            folder=home/('run'+str(n))
            folder.mkdir()
            child=root/('component'+str(n))
            child.mkdir()
            (child/'source.py').write_text('x = 42')
            session_scope.configure('select',[str(root),child.name])
            plan=dict(mode='code',level='full',root=str(child),
                      tasks=[dict(provider='codex',question='hidden request',files=['source.py'])])
            if n==0:
                plan['titles']=['CCC 개발','Python 3 확인','경로 2']
            # Use the real CLI entry point, replacing provider IO only.
            plan_file=home/('plan'+str(n))
            plan_file.write_text(json.dumps(plan))
            folder.rmdir()
            with patch.object(flow,'images',return_value=[]),patch.object(flow.Peers,'approve',approve),\
                 patch.object(sys,'argv',['ccc_preview.py','wave','ready',str(plan_file),str(folder)]):
                assert ccc_preview.main()==0
            raw=sock.recv(2048)
            assert all(item not in raw for item in (account.encode(),b'hidden request',b'component',b'source.py'))
            frame=json.loads(raw)
            assert frame['titles']==json.loads((folder/'plan.json').read_bytes())['titles']
            received.append(frame)
        assert received[0]['session']!=received[1]['session']
        assert received[0]['titles']==['CCC 개발','Python 3 확인','경로 2','']
        assert received[1]['titles']==['개발 세션','코드 변경과 검증','첫 번째 작업','']
        print('PASS distinct event sessions, plan titles, missing and invalid label fallback')


if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        check(Path(sys.argv[1]).resolve(),Path(tmp))
