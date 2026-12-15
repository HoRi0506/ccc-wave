"""Installed dashboard, two concurrent setup clients, real socket and SSE. No model calls."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit


def exercise(binary, home):
    env = dict(os.environ, HOME=str(home), CCC_SESSION_ID='common-parent')
    for name in ('CCC_LIVE_SOCKET','CCC_LIVE_DEMO','CCC_DASHBOARD_KEY_FILE'):
        env.pop(name, None)
    subprocess.run([binary,'setup'],env=env,check=True,stdout=subprocess.DEVNULL)
    base = home/'Library/Application Support/CCC'
    runtime = base/'wave/current'
    endpoint = Path((base/'dashboard/viewer').read_text().split('CCC_LIVE_SOCKET=')[1].strip())
    endpoint.parent.mkdir(mode=0o700)
    server = runtime/'target/ccc-shared/ccc_dashboard'
    proc = subprocess.Popen([server,endpoint.parent],env=env,stdout=subprocess.PIPE,text=True)
    try:
        url = urlsplit(proc.stdout.readline().strip())
        def setup(thread):
            return subprocess.check_output([binary,'dashboard'],
                env=dict(env,CODEX_THREAD_ID=thread))
        with ThreadPoolExecutor(2) as pool:
            links = list(pool.map(setup,['alpha','beta']))
        assert links[0] == links[1] == setup('alpha')
        client = HTTPConnection('127.0.0.1',url.port,timeout=5)
        client.request('GET','/events',headers={'Authorization':'Bearer '+url.fragment})
        with client.getresponse() as response:
            assert response.status==200
            def snapshot():
                for line in response:
                    if line.startswith(b'data: '):
                        return json.loads(line[6:])
                raise AssertionError('stream closed')
            current = snapshot()
            while len(current.get('sessions',[])) < 2:
                current = snapshot()
            assert current['entries']==[] and len(current['sessions'])==2
            sys.path.insert(0,str(runtime/'scripts'))
            from cgo_live import Live
            sys.path.insert(0,str(runtime/'scripts/wave'))
            from public_labels import captions
            from board_health import probe
            assert probe(url.port)=='0.0.7'
            os.environ['HOME']=str(home)
            os.environ['CCC_LIVE_SOCKET']=str(endpoint)
            os.environ.pop('CCC_LIVE_DEMO',None)
            aliases=set()
            for thread in ('alpha','beta'):
                os.environ['CCC_SESSION_ID']=thread
                live=Live(home/thread,1)
                aliases.add(live.data['session'])
                public = 'Python 3 확인' if thread=='alpha' else 'API 조사'
                live.data['titles']=captions(['CCC 개발',public,'한글과 ABC','수정 확인'],parallel=True)
                live.data['limit']=5
                live.send('odyssey','running')
            while len(current['entries']) < 2:
                current=snapshot()
            assert {e['frame']['titles'][1] for e in current['entries']}=={'Python 3 확인','API 조사'}
            assert all(e['created']>0 for e in current['entries'])
            assert aliases==set(current['sessions'])=={e['frame']['session'] for e in current['entries']}
            assert all(word not in json.dumps(current) for word in ['alpha','beta','common-parent'])
        print('PASS two setup sessions, one link, separate live requests, no raw IDs')
    finally:
        proc.terminate()
        proc.wait()
        endpoint.unlink(missing_ok=True)
        endpoint.parent.rmdir()


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(sys.argv[1]).resolve(),Path(tmp))
