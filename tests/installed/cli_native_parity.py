"""Compare two CLI builds using only synthetic HOME, accounts and dashboard data."""
from contextlib import contextmanager
import os
import fcntl
import shutil
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread


def cli(binary, home, words, thread=''):
    env = dict(HOME=str(home), PATH='/usr/bin:/bin', CODEX_THREAD_ID=thread)
    r = subprocess.run([binary, *words.split()], env=env, capture_output=True, timeout=10)
    return r.returncode, r.stdout.decode()


def fixture(home, scripts):
    base = home/'Library/Application Support/CCC'
    base.mkdir(parents=True, mode=0o700)
    root = base/'wave/current'
    root.mkdir(parents=True)
    (root/'scripts').symlink_to(scripts, target_is_directory=True)
    engine = root/'target/ccc-build/debug/ccc-orchestrator'
    engine.parent.mkdir(parents=True)
    engine.write_text('#!/bin/sh\necho \'"standalone 1.2.3"\'\n')
    engine.chmod(0o700)
    viewer = root/'target/ccc-shared/ccc_dashboard'
    viewer.parent.mkdir()
    viewer.touch(mode=0o700)
    return base


def compare(old, new, home, words, thread=''):
    baseline = cli(old, home, words, thread)
    current = cli(new, home, words, thread)
    assert baseline == current, (words, baseline, current)
    return current


def logging(old, new, home, base):
    flag = base/'diagnostics.enabled'
    log = base/'diagnostics.jsonl'
    other = base/'other'
    other.write_bytes(b'on')
    n = 0
    for prefix in ('logs', 'csetup logging'):
        for state in ('missing', 'enabled', 'invalid', 'linked', 'unsafe', 'retained', 'dangling'):
            for mode in ('', ' on', ' off'):
                pairs = []
                for binary in (old, new):
                    flag.unlink(missing_ok=True)
                    log.unlink(missing_ok=True)
                    base.chmod(0o755 if state == 'unsafe' else 0o700)
                    if state == 'enabled':
                        flag.write_bytes(b'on')
                    if state == 'invalid':
                        flag.write_bytes(b'bad')
                    if state == 'linked':
                        flag.symlink_to(other)
                    if state == 'retained':
                        log.write_bytes(b'keep')
                    if state == 'dangling':
                        log.symlink_to(base/'absent')
                    result = cli(binary, home, prefix + mode)
                    pairs.append((result, flag.is_symlink(), flag.read_bytes() if flag.exists() else None,
                                  flag.lstat().st_mode if flag.exists() else None))
                    assert other.read_bytes() == b'on'
                    if state == 'retained':
                        assert log.read_bytes() == b'keep'
                assert pairs[0] == pairs[1], (state, mode, pairs)
                n += 1
    assert compare(old, new, home, 'logs path')[0] == 0
    assert compare(old, new, home, 'csetup logging invalid')[0] == 2
    marker = (base/'wave/current/scripts').resolve().parent/'.ccc-owned'
    with marker.open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert compare(old, new, home, 'logs on')[0] == 1
        assert not flag.exists()
    for binary in (old, new):
        assert cli(binary, home, 'logs on')[0] == 0
        assert flag.read_bytes() == b'on'
        assert cli(binary, home, 'logs off')[0] == 0
    print('PASS logging', n+4)


@contextmanager
def response(payload):
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('127.0.0.1', 49364))
        server.listen()
        server.settimeout(5)
        calls = []

        def serve():
            for _ in range(2):
                client, _ = server.accept()
                with client:
                    client.settimeout(3)
                    data = client.recv(4096)
                    calls.append(data)
                    client.sendall(payload)

        worker = Thread(target=serve)
        worker.start()
        yield
        worker.join()
        assert len(calls) == 2
        assert all(c.startswith(b'GET / ') and b'#' not in c and b'a'*64 not in c for c in calls)


def board(old, new, home, base, online):
    for thread in ('', 'test', ' '):
        code, text = compare(old, new, home, 'doctor', thread)
        assert code == 0 and 'offline or not configured' in text
    if not online:
        print('PASS offline 3')
        return
    d = base/'dashboard'
    d.mkdir(mode=0o700)
    key, viewer = d/'key', d/'viewer'
    key.write_text('a'*64)
    key.chmod(0o600)
    with TemporaryDirectory(prefix='ccc-live-', dir='/tmp') as tmp, socket.socket(
            socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        path = Path(tmp)/'events'
        sock.bind(str(path))
        path.chmod(0o700)
        viewer.write_text('CCC · 읽기 전용 · 브라우저에서 열기 http://127.0.0.1:49364/#'
                          + 'a'*64 + '\nCCC_LIVE_SOCKET=' + str(path) + '\n')
        viewer.chmod(0o600)
        for target in (key, viewer, d, path):
            mode = target.stat().st_mode
            target.chmod(0o755)
            assert 'offline' in compare(old, new, home, 'doctor')[1]
            target.chmod(mode)
        for version in ['0.0.9', '0.0.16', '0.0.8', '0.0.016', '0.0.17', 'bad']:
            body = f'<title>CCC</title><meta name="ccc-dashboard" content="{version}">'.encode()
            for chunked in (False, True):
                data = b'HTTP/1.1 200 OK\r\n'
                if chunked:
                    data += b'Transfer-Encoding: chunked\r\n\r\n'
                    data += b'%x\r\n%s\r\n0\r\n\r\n' % (len(body), body)
                else:
                    data += b'Content-Length: %d\r\n\r\n%s' % (len(body), body)
                with response(data):
                    text = compare(old, new, home, 'doctor')[1]
                    assert ('HTTP and local socket' in text) == (version in ['0.0.9', '0.0.16'])
    print('PASS board 19')


if __name__ == '__main__':
    os.umask(0o077)
    before, after, source = [str(Path(p).resolve()) for p in sys.argv[1:4]]
    with TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        scripts = home/'build/scripts'
        shutil.copytree(source, scripts)
        (scripts.parent/'.ccc-owned').touch(mode=0o600)
        root = fixture(home, scripts)
        logging(before, after, home, root)
        board(before, after, home, root, '--isolated-loopback' in sys.argv)
