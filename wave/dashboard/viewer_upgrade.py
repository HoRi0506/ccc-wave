"""Handoff of a managed local viewer. No worker or editor process control."""
import ctypes
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import dashboard


def owner(server, endpoint, port):
    """Require a unique listener, exact executable, owner and socket directory."""
    if sys.platform == 'linux':
        from linux_listener import owner as linux_owner
        return linux_owner(server, endpoint, port)
    result = subprocess.check_output(
        ['/usr/sbin/lsof','-nP','-t','-a',f'-iTCP:{port}','-sTCP:LISTEN'],
        stderr=subprocess.DEVNULL, timeout=5)
    pid = int(result.strip())
    if pid <= 1:
        raise ValueError()
    path = ctypes.create_string_buffer(4096)
    proc = ctypes.CDLL('/usr/lib/libproc.dylib')
    if proc.proc_pidpath(pid, path, len(path)) <= 0 or path.value != os.fsencode(server):
        raise ValueError()
    details = subprocess.check_output(
        ['/bin/ps','-ww','-p',str(pid),'-o','uid=,command='], timeout=5).decode().split(None,1)
    command = f'{server} {Path(endpoint).parent}'
    if len(details) != 2 or details[0] != str(os.getuid()) or details[1] not in (
            command+'\n', command+' --restore\n'):
        raise ValueError()
    return pid


def busy(snapshot):
    # Only a verified later revision of this exact request can supersede
    # a missing terminal event. Never infer completion from elapsed time.
    frames = [e['frame'] for e in snapshot['entries'] if not e['frame']['demo']]
    completed = {}
    for frame in frames:
        if frame.get('session') and any(r[0] == 'result' and r[3] == 'verified'
                                        for r in frame['rows']):
            key = frame['session'], frame['id']
            completed[key] = max(completed.get(key, 0), frame['revision'])
    for frame in frames:
        key = frame.get('session'), frame.get('id')
        if completed.get(key, 0) > frame.get('revision', 0):
            continue
        rows = frame['rows']
        if any(r[3] in ('running', 'reserved', 'saved') for r in rows):
            return True
        # Worker completion and the next review are different events. The
        # absence of a running row between them is not a terminal receipt.
        started = any(r[0] in ('work', 'review', 'checks', 'final', 'confirm') for r in rows)
        terminal = any(r[3] in ('anchor', 'failed', 'revise') or
                       (r[0] == 'result' and r[3] == 'verified') for r in rows)
        if started and not terminal:
            return True
    return False


def idle(url, wait):
    address = urlsplit(url)
    client = HTTPConnection('127.0.0.1',address.port,timeout=12 if wait else 3)
    try:
        client.request('GET','/events',headers={'Authorization':'Bearer '+address.fragment})
        with client.getresponse() as response:
            if response.status != 200:
                raise ValueError()
            for line in response:
                if line.startswith(b'data: '):
                    state = json.loads(line[6:])
                    if not busy(state):
                        return state
                    if not wait:
                        return None
    finally:
        client.close()
    raise ValueError()


def saved(fd, key, state):
    if not state['entries']:
        return True
    name = 'checkpoint-'+hashlib.sha256(key.encode()).hexdigest()+'.json'
    # SSE may be published just before the atomic checkpoint rename.
    for _ in range(50):
        try:
            data = dashboard._read_private(fd,name,262144)
            if data and json.loads(data)['version'] == state['version']:
                return True
        except FileNotFoundError:
            pass
        time.sleep(.02)
    return False


def restore_aliases(state, endpoint):
    # Pre-0.0.8 checkpoints omitted waiting conversations.
    if 'disconnected' in state:
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.settimeout(1)
        for alias in reversed(state.get('sessions', [])):
            channel.sendto(json.dumps({'presence':alias}).encode(),endpoint)


def handoff(fd, old, viewer, pid):
    url, endpoint = viewer
    addr = urlsplit(url)
    if not dashboard._lock(fd) or dashboard.shared_viewer() != viewer:
        return False
    root = SCRIPTS.parent
    if (root.parent/'current').resolve() != root or not dashboard._server():
        return False
    state = idle(url,False)
    if state is None or not saved(fd,addr.fragment,state):
        return False
    if owner(old,endpoint,addr.port) != pid or idle(url,False) != state:
        return False
    if sys.platform == 'linux':
        from linux_listener import retire
        retire(pid, old, endpoint, addr.port)
    else:
        os.kill(pid, signal.SIGTERM)
    for _ in range(100):
        if dashboard._probe(endpoint) != 'live':
            break
        time.sleep(.02)
    else:
        return False
    key_path = str(Path.home().joinpath(*dashboard.SHARED_PARTS,'key'))
    try:
        if dashboard._recover(endpoint,addr.fragment,key_path):
            restore_aliases(state, endpoint)
            return True
    finally:
        if dashboard._probe(endpoint) != 'live':
            dashboard.SERVER = old
            dashboard._recover(endpoint,addr.fragment,key_path)
    return False


def upgrade(wait=False):
    viewer = dashboard.shared_viewer()
    if not viewer:
        return 'offline'
    root = SCRIPTS.parent
    previous = (root.parent/'previous').resolve(strict=True)
    if previous.parent != root.parent or not previous.name.startswith('build-'):
        raise ValueError()
    old = previous/'target/ccc-shared/ccc_dashboard'
    # Identical bytes only short-circuit off Linux: on Linux every setup creates a
    # new build path and retires the previous one, so the full handoff must run.
    if not sys.platform.startswith('linux') and old.read_bytes() == dashboard.SERVER.read_bytes():
        return 'unchanged'
    pid = owner(old, viewer[1], urlsplit(viewer[0]).port)
    if idle(viewer[0],wait) is None:
        # Keep both builds alive across the detached wait and viewer handoff.
        from build_lease import acquire
        with acquire(previous) as prior, acquire(root) as active:
            subprocess.Popen([sys.executable, '-EsB', __file__, '--idle'], cwd='/',
                             pass_fds=(prior.fileno(), active.fileno()),
                             start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             env={'HOME': str(Path.home()), 'PATH': '/usr/bin:/bin'})
        return 'waiting for active work to finish'
    fd = dashboard._shared_dir()
    try:
        return 'updated' if handoff(fd,old,viewer,pid) else 'deferred'
    finally:
        os.close(fd)


if __name__ == '__main__':
    try:
        status = upgrade(sys.argv[1:]==['--idle'])
    except Exception:
        status = 'deferred'
    if status == 'deferred':
        print('Dashboard update deferred. Finish work and restart the viewer.')
    elif status != 'offline':
        print('Dashboard:', status)
