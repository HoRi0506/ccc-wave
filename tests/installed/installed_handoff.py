"""Check a real deferred viewer upgrade with two active local conversations.

Arguments: old CLI, new CLI, old viewer, new viewer, alternate loopback port.
Build both test viewers for that port. This test never uses the default port.
"""
import json
import os
from http.client import HTTPConnection
from urllib.parse import urlsplit
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from acceptance.test_handoff import ready
from acceptance.test_sessions import matches


def observe(url, expected, active):
    address = urlsplit(url)
    client = HTTPConnection('127.0.0.1',address.port,timeout=10)
    try:
        client.request('GET','/events',headers={'Authorization':'Bearer '+address.fragment})
        with client.getresponse() as stream:
            assert stream.status == 200
            for line in stream:
                if not line.startswith(b'data: '):
                    continue
                frames = [e['frame'] for e in json.loads(line[6:])['entries']]
                if not matches([[f['session'],f['id']] for f in frames],expected):
                    continue
                running = sum(any(r[3]=='running' for r in f['rows']) for f in frames)
                if running == active:
                    return
        raise AssertionError('unexpected end of viewer stream')
    finally:
        client.close()


def exercise(home, old_cli, new_cli, old_viewer, new_viewer, alternate):
    port = int(alternate)
    assert 49152 <= port <= 65535 and port != 49364
    os.environ['HOME'] = str(home)
    for key in list(os.environ):
        if key.startswith('CCC_'):
            del os.environ[key]
    base = home/'Library/Application Support/CCC'
    current = base/'wave/current'
    config = base/'dashboard/viewer'
    def install(cli, fixture):
        subprocess.run([cli,'setup'],check=True,stdout=subprocess.DEVNULL)
        root = current.resolve(strict=True)
        server = root/'target/ccc-shared/ccc_dashboard'
        shutil.copyfile(fixture,server)
        return server

    old = install(old_cli,old_viewer)
    config.write_text(config.read_text().replace(':49364/',f':{port}/'))
    endpoint = config.read_text().split('CCC_LIVE_SOCKET=')[1].strip()
    directory = Path(endpoint).parent
    directory.mkdir(mode=0o700)
    child = subprocess.Popen([old,directory],cwd='/',stdout=subprocess.PIPE,
                             env={'CCC_DASHBOARD_KEY_FILE':str(base/'dashboard/key')})
    replacement = None
    try:
        assert child.stdout.readline().startswith(f'http://127.0.0.1:{port}/#'.encode())
        new = install(new_cli,new_viewer)
        scripts = current.resolve()/'scripts'
        source = scripts/'dashboard.py'
        source.write_text(source.read_text().replace(':49364/',f':{port}/'))
        sys.path[:0] = [str(scripts/'wave'),str(scripts)]
        import dashboard
        import presence
        import viewer_upgrade as upgrade
        from cgo_live import Live
        url, live_socket = dashboard.shared_viewer()
        assert live_socket == endpoint and upgrade.owner(old,endpoint,port)==child.pid
        os.environ['CCC_LIVE_SOCKET'] = endpoint
        lanes, expected = [], {}
        for name in ('one','two'):
            os.environ['CODEX_THREAD_ID'] = name
            assert presence.register(endpoint)
            frame = Live(home/name,1)
            frame.data['limit'] = 5
            frame.send('odyssey','running')
            expected[frame.data['id']] = presence.current_alias(endpoint)
            lanes.append(frame)
        observe(url,expected,2)
        assert upgrade.idle(url,False) is None
        # Use the normal launcher, including its independent --idle process.
        assert upgrade.upgrade() == 'waiting for active work to finish'
        conflict = subprocess.run([new_cli, 'setup'], capture_output=True, text=True)
        assert conflict.returncode and 'still using' in conflict.stderr
        assert old.is_file() and current.resolve() == new.parents[2]
        for i,frame in enumerate(lanes):
            frame._update('odyssey',0,0,'verified')
            frame._update('result',0,0,'verified')
            frame._publish()
            if i == 0:
                observe(url,expected,1)
                assert upgrade.idle(url,False) is None and child.poll() is None
        # Only the test server has a watchdog. No providers run during this test.
        child.wait(timeout=30)
        until = time.monotonic()+10
        while time.monotonic()<until:
            if dashboard.shared_viewer()==(url,endpoint):
                replacement = upgrade.owner(new,endpoint,port)
                break
            time.sleep(.05)
        assert replacement and replacement != child.pid
        state = upgrade.idle(url,False)
        frames = [entry['frame'] for entry in state['entries']]
        assert matches([[f['session'],f['id']] for f in frames],expected)
        assert set(state['sessions'])==set(expected.values())
        assert ready([[r[3] for r in f['rows']] for f in frames])
        assert all(any(r[0]=='result' and r[3]=='verified' for r in f['rows']) for f in frames)
        print('PASS automatic handoff, unchanged URL, two sessions and both results preserved')
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait()
        if replacement and upgrade.owner(new,endpoint,port)==replacement:
            os.kill(replacement,signal.SIGTERM)


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp),*sys.argv[1:])
