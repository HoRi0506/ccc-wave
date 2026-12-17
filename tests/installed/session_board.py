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


def check_setup(binary, runtime, env, home, url, endpoint):
    import re
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from acceptance.setup_contract import connected
    skill = (runtime/'.agents/skills/csetup/SKILL.md').read_text()
    steps = re.findall(r'\bS (scope|dashboard|sessions|tools|install)(?![a-zA-Z])', skill.split('연결 확인 후 이 컴퓨터의 상황판')[0])
    assert '$csetup 셋업해줘' in skill and connected(steps), steps
    project = home/'example'
    project.mkdir()
    (project/'source.py').write_text('x = 1\n')
    def call(*args):
        return subprocess.check_output([binary, 'csetup', *args], cwd=project,
                                       env=dict(env, CODEX_THREAD_ID='alpha'))
    assert json.loads(call('scope'))['state'] == 'unscoped'
    # The private test server uses an ephemeral port, not the user's fixed port.
    from unittest.mock import patch
    sys.path[:0] = [str(runtime/'scripts'), str(runtime/'scripts/wave')]
    import presence
    import session_control
    def status():
        with patch.dict(os.environ, CODEX_THREAD_ID='alpha'):
            return session_control.observe(url.geturl(), presence.current_alias(str(endpoint)))
    assert call('dashboard').strip().startswith(b'http://')
    assert status()['current'] == 'connected'
    call('tools', str(project))
    assert status()['current'] == 'connected'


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
        check_setup(binary, runtime, env, home, url, endpoint)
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
            assert probe(url.port) in ('0.0.9', '0.0.10', '0.0.11', '0.0.12', '0.0.13', '0.0.14', '0.0.15', '0.0.16')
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
            # A corrected request replaces only its own stopped revision.
            def selected(data):
                return next(e for e in data['entries'] if e['frame']['id']==live.data['id'])
            start=selected(current)['created']
            for revision, terminal in [(2, 'failed'), (3, 'anchor')]:
                live._update('odyssey', 0, 0, terminal)
                live._update('result', 0, 0, terminal)
                live._publish()
                live=Live(home/'beta',revision)
                live.data['limit']=5
                live.data['titles']=captions(['CCC 개발','API 조사','한글과 ABC','수정 확인'],parallel=True)
                live._update('work',1,0,'pending','opus','medium')
                live._update('work',2,0,'pending','sol','high')
                live._publish()
                while selected(current)['frame']['revision'] < revision:
                    current=snapshot()
                assert len(current['entries'])==2 and selected(current)['created']==start
                assert {e['frame']['session'] for e in current['entries']}==aliases
                assert [row[1] for row in selected(current)['frame']['rows']]==[1,2]
            # Exercise installed command handlers on this test viewer's random port.
            import ccc_preview
            import session_control
            import presence
            from unittest.mock import patch
            from io import StringIO
            from contextlib import redirect_stdout
            viewer = (url.geturl(), str(endpoint))
            def command(thread, *args):
                output = StringIO()
                with patch.dict(os.environ, CODEX_THREAD_ID=thread), patch.object(
                        ccc_preview, 'existing_viewer', return_value=viewer), patch.object(
                        sys, 'argv', ['ccc_preview.py', *args]), redirect_stdout(output):
                    assert ccc_preview.main() == 0
                return json.loads(output.getvalue())
            assert command('beta','cclose') == dict(connected=1, disconnected=1, current='disconnected')
            assert command('beta','cclose')['current']=='disconnected'
            assert command('alpha','csetup','sessions')['current']=='connected'
            live._update('work',1,0,'running','opus','medium')
            live._publish()
            while selected(current)['frame']['seq'] < live.data['seq']:
                current=snapshot()
            assert current['disconnected']==[live.data['session']]
            assert len(current['entries'])==2
            setup('beta')
            with patch.dict(os.environ, CODEX_THREAD_ID='beta'):
                stats=session_control.observe(viewer[0], presence.current_alias(viewer[1]), 'connected')
                assert stats == dict(connected=2, disconnected=0, current='connected')
        print('PASS two sessions, revisions, current-only disconnect, continued work, reconnect')
    finally:
        proc.terminate()
        proc.wait()
        endpoint.unlink(missing_ok=True)
        endpoint.parent.rmdir()


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(sys.argv[1]).resolve(),Path(tmp))
