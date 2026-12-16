"""Deliver a terminal frame without launching a provider or replaying a task."""
import json
import socket
import time
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit

from delivery_match import match


def classify(snapshot, expected):
    # Only an explicit server restore marker can stand in for an unfinished row.
    # A real Anchor is never overwritten by a conflicting completion.
    from copy import deepcopy
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('entries'), list):
        return 'conflict'
    snapshot = deepcopy(snapshot)
    for entry in snapshot['entries']:
        if not isinstance(entry, dict) or not isinstance(entry.get('frame'), dict):
            return 'conflict'
        frame = entry['frame']
        if (entry.get('interrupted_result') is True
                and frame.get('id') == expected['id']
                and frame['revision'] == expected['revision']
                and frame['seq'] < expected['seq']):
            for row in frame['rows']:
                if row[0] == 'result' and row[3] == 'anchor':
                    row[3] = 'running'
    return match(snapshot, expected)


def transmit(live):
    if getattr(live,'supports_pulse',0) == 6:
        from frame_transport import transmit as send_frame
        return send_frame(live)
    from cgo_live import MAX_BYTES
    raw = live._encode()
    if len(raw) > MAX_BYTES:
        raw = live._encode(titles=False)
    if len(raw) > MAX_BYTES:
        raise ValueError('terminal frame too large')
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.setblocking(False)
        live._send(sock, raw)


def attempt(live, url):
    """Read before writing. The short I/O deadline applies to the viewer only."""
    address = urlsplit(url)
    if address.scheme != 'http' or address.hostname != '127.0.0.1' or not address.fragment:
        return 'conflict'
    client = HTTPConnection('127.0.0.1', address.port, timeout=1)
    try:
        client.request('GET', '/events', headers={'Authorization': 'Bearer '+address.fragment})
        with client.getresponse() as response:
            if response.status != 200:
                return 'pending'
            sent = False
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                line = response.readline(524288)
                if not line:
                    break
                if not line.startswith(b'data: '):
                    continue
                state = classify(json.loads(line[6:]), live.data)
                if state != 'missing':
                    return state
                if not sent:
                    transmit(live)
                    sent = True
        return 'pending'
    finally:
        client.close()


def deliver(live):
    from dashboard import shared_viewer
    if not live.socket:
        return 'pending'
    viewer = shared_viewer(expected_endpoint=live.socket)
    if not viewer or 'session' not in live.data or live.data['demo']:
        # Preserve best-effort support for private custom viewers.
        try:
            transmit(live)
        except (OSError, ValueError):
            pass
        return 'pending'
    for _ in range(2):
        try:
            status = attempt(live, viewer[0])
        except (OSError, HTTPException):
            continue
        except (ValueError, TypeError, KeyError, IndexError):
            return 'conflict'
        if status != 'pending':
            return status
    return 'pending'
