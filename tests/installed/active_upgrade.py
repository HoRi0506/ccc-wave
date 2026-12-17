"""Run in a separate process. Only approval is simulated, no provider access."""
from contextlib import redirect_stdout
from http.client import HTTPConnection
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acceptance.resource_window import summarize
from acceptance.board_window import trend


def snapshot(url):
    conn = HTTPConnection('127.0.0.1', url.port, timeout=5)
    try:
        conn.request('GET', '/events', headers={'Authorization': 'Bearer ' + url.fragment})
        with conn.getresponse() as response:
            assert response.status == 200
            return next(json.loads(line[6:]) for line in response if line.startswith(b'data: '))
    finally:
        conn.close()


def exercise(home, binary, requests=64, sessions=1, interval=0):
    assert interval >= 0
    assert 1 <= sessions <= 8
    assert 64 <= requests <= 4096
    os.environ.update(HOME=str(home), CODEX_THREAD_ID='upgrade-fixture')
    os.environ.pop('CCC_LIVE_SOCKET', None)
    os.environ.pop('CCC_DASHBOARD_KEY_FILE', None)
    active = home/'Library/Application Support/CCC/wave/current'

    def install():
        subprocess.run([binary, 'setup'], check=True, stdout=subprocess.DEVNULL)
        return active.resolve(strict=True)

    old = install()
    scripts = old/'scripts'
    sys.path[:0] = [str(scripts/'wave'), str(scripts)]
    import flow

    work = home/'project'
    work.mkdir()
    (work/'source.py').write_text('x = 1\n')
    plan = home/'plan'
    plan.write_text(json.dumps(dict(mode='code', level='full', root=str(work),
        tasks=[dict(provider='codex', question='change x', files=['source.py'])])))
    spool = home/'requests'
    spool.mkdir()
    consumed = 0

    def approve(peer, *args):
        nonlocal consumed
        peer.event('odyssey', 'running', 0, dict(provider='claude', effort='high'))
        if not consumed:
            current = install()
            assert current != old
            for action in ('setup', 'uninstall'):
                result = subprocess.run([binary, action], capture_output=True, text=True)
                assert result.returncode and 'still using' in result.stderr, result.stderr
                assert active.resolve(strict=True) == current
                assert (scripts/'ccc_preview.py').is_file()
        consumed += 1
        peer.event('odyssey', 'verified', 0, dict(provider='claude', effort='high'))

    server = old/'target/ccc-shared/ccc_dashboard'
    samples, runners = [], []
    with subprocess.Popen([server, home], stdout=subprocess.PIPE, text=True) as viewer:
        try:
            url = urlsplit(viewer.stdout.readline().strip())
            os.environ['CCC_LIVE_SOCKET'] = str(home/'events')
            start = time.monotonic()
            for i in range(requests):
                if interval:
                    time.sleep(max(0, start+i*interval-time.monotonic()))
                if sessions > 1:
                    os.environ['CODEX_THREAD_ID'] = 'fixture-' + str(i % sessions)
                run = spool/str(i)
                entry = active.resolve(strict=True)/'scripts/ccc_preview.py'
                argv = [str(entry), 'wave', 'ready', str(plan), str(run)]
                with patch.object(flow, 'images', return_value=[]), \
                        patch.object(flow.Peers, 'approve', approve), \
                        patch.object(sys, 'argv', argv), redirect_stdout(StringIO()):
                    try:
                        runpy.run_path(str(entry), run_name='__main__')
                    except SystemExit as exc:
                        assert exc.code == 0, exc.code
                assert (run/'approved.json').is_file()
                if i == 0 or (i+1) % 64 == 0 or i+1 == requests:
                    state = snapshot(url)
                    assert 1 <= len(state['entries']) <= 32 and viewer.poll() is None
                    rss = int(subprocess.check_output(['ps', '-p', str(viewer.pid), '-o', 'rss=']))
                    runners.append(1024 * int(subprocess.check_output(
                        ['ps', '-p', str(os.getpid()), '-o', 'rss='])))
                    # Python 3.9 recursive glob retains the entire set of visited
                    # paths. Keep the measurement overhead bounded by directory size.
                    size = sum(os.stat(os.path.join(base,name)).st_size
                               for base, _, names in os.walk(spool) for name in names)
                    samples.append((rss * 1024, size))
                    if interval:
                        print(i+1, round(time.monotonic()-start, 2), rss, size, file=sys.stderr, flush=True)
            assert consumed == requests
        finally:
            viewer.terminate()
    install()
    assert not old.exists()
    print(json.dumps(dict(elapsed=round(time.monotonic()-start, 2), requests=requests, sessions=sessions, runner_rss=runners, retained=len(state['entries']),
                          trend=trend(samples, max(1, len(samples)//4)), window=summarize(samples), samples=samples)))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp), Path(sys.argv[1]).resolve(),
                 int(sys.argv[2]) if len(sys.argv) > 2 else 64,
                 int(sys.argv[3]) if len(sys.argv) > 3 else 1,
                 float(sys.argv[4]) if len(sys.argv) > 4 else 0)
