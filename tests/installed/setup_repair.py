"""Isolated CLI restoration and real dashboard presence, without account credentials."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import urlsplit


def check(binary, home):
    env = dict(HOME=str(home), PATH='/usr/bin:/bin')
    base = home/'Library/Application Support/CCC'
    runtime = base/'wave/current'
    def repair():
        result = subprocess.run([binary, 'doctor', '--repair'], env=env, cwd=home,
                                capture_output=True, text=True)
        assert result.returncode == 1 and 'setup incomplete' in result.stderr, result.stderr
        assert 'subscription: unconfirmed' in result.stderr
        assert 'needs_session' in result.stderr and 'http://' not in result.stderr
        return result.stderr

    assert 'Restoring' in repair()
    assert 'Restoring' not in repair()
    before = runtime.resolve()
    (runtime/'scripts/wave/connection_action.py').rename(home/'missing')
    assert 'Restoring' in repair()
    assert runtime.resolve() != before and (runtime/'scripts/wave/connection_action.py').is_file()
    endpoint = Path((base/'dashboard/viewer').read_text().split('CCC_LIVE_SOCKET=')[1].strip())
    endpoint.parent.mkdir(mode=0o700)
    sys.path[:0] = [str(runtime/'scripts/wave'),str(runtime/'scripts')]
    import setup_health
    import board_health
    import presence
    import session_control
    with subprocess.Popen([runtime/'target/ccc-shared/ccc_dashboard', endpoint.parent],
                          stdout=subprocess.PIPE, text=True, env=env) as server:
        try:
            url = urlsplit(server.stdout.readline().strip())
            viewer = (url.geturl(), str(endpoint))
            probe = board_health.probe
            with patch.dict(os.environ, dict(env,CODEX_THREAD_ID='setup-repair'),clear=True), \
                    patch('dashboard.shared_viewer', return_value=viewer), \
                    patch.object(board_health, 'probe', side_effect=lambda: probe(url.port)):
                assert setup_health.connection() == 'reconnected'
                assert setup_health.connection() == 'connected'
                assert presence.disconnect(str(endpoint))
                alias = presence.current_alias(str(endpoint))
                session_control.observe(viewer[0],alias,'disconnected')
                assert setup_health.connection() == 'reconnected'
                session_control.observe(viewer[0],alias,'connected')
        finally:
            server.terminate()
    endpoint.unlink(missing_ok=True)
    endpoint.parent.rmdir()
    print('PASS restored missing runtime, login warning, initial registration and disconnect recovery')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir='/private/tmp') as folder:
        check(Path(sys.argv[1]).resolve(),Path(folder))
