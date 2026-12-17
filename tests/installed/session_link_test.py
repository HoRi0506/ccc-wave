import os,sys,tempfile,subprocess
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import json
from http.client import HTTPConnection
os.umask(0o077)
with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
    home=Path(tmp)
    env=dict(os.environ,HOME=tmp)
    for key in ['CCC_LIVE_SOCKET','CCC_LIVE_DEMO','CCC_DASHBOARD_KEY_FILE']:
        env.pop(key,None)
    subprocess.run([sys.argv[1],'setup'],env=env,check=True,stdout=subprocess.DEVNULL)
    runtime=home/'Library/Application Support/CCC/wave/current'
    endpoint=home/'events'
    proc=subprocess.Popen([runtime/'target/ccc-shared/ccc_dashboard',tmp],env=env,stdout=subprocess.PIPE,text=True)
    try:
        address=proc.stdout.readline().strip()
        u=urlsplit(address)
        assert u.hostname=='127.0.0.1' and len(u.fragment)==64
        code="""import sys,os
from unittest.mock import patch
sys.path[:0]=[sys.argv[1]+'/wave',sys.argv[1]]
import dashboard,setup_viewer
with patch.object(dashboard,'shared_viewer',return_value=(sys.stdin.readline().strip(),sys.argv[2])):
    import focus_link, session_control
    link=setup_viewer.connect()[0]
    private=link.rsplit(':',1)[0]
    fixed='http://127.0.0.1:49364/'
    observe=session_control.observe
    def local(url, alias):
        return observe(private, alias)
    with patch.object(dashboard,'shared_viewer',return_value=(fixed+'#'+private.split('#')[1],sys.argv[2])), patch.object(session_control,'observe',local):
        assert focus_link.current()==dict(state='connected',url=fixed+'#session='+link[-16:])
    print(link)"""
        def client(name):
            return subprocess.check_output([sys.executable,'-B','-c',code,str(runtime/'scripts'),str(endpoint)],
                  env=dict(env,CODEX_THREAD_ID=name),input=address,text=True).strip()
        with ThreadPoolExecutor(2) as pool:
            a,b=pool.map(client,['alpha','beta'])
        assert a!=b and client('alpha')==a
        assert all(link.startswith(address+':') for link in (a,b))
        c=HTTPConnection('127.0.0.1',u.port,timeout=5)
        c.request('GET','/events',headers={'Authorization':'Bearer '+u.fragment})
        with c.getresponse() as stream:
            assert stream.status==200
            for line in stream:
                if line.startswith(b'data: '):
                    data=json.loads(line[6:])
                    if len(data.get('sessions',[]))>=2:break
            assert set(data['sessions'])=={a[-16:],b[-16:]}
        print('PASS same server, two concurrent clients, distinct session aliases, reconnect and SSE match')
    finally:
        proc.terminate()
        proc.wait()
