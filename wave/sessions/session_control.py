"""Read-only viewer status and current-conversation disconnect confirmation."""
from http.client import HTTPConnection, HTTPException
import json
import sys
from urllib.parse import urlsplit

import presence
from session_listing import summarize


def observe(url, current, expected=None):
    address = urlsplit(url)
    if address.scheme != 'http' or address.hostname != '127.0.0.1' or not address.fragment:
        raise ValueError('invalid viewer')
    client = HTTPConnection('127.0.0.1', address.port, timeout=2)
    try:
        client.request('GET', '/events', headers={'Authorization': 'Bearer '+address.fragment})
        with client.getresponse() as response:
            if response.status != 200:
                raise ValueError('viewer rejected request')
            for _ in range(64):
                line = response.readline(524288)
                if not line:
                    break
                if line.startswith(b'data: '):
                    result = summarize(json.loads(line[6:]), current)
                    if not expected or result['current'] == expected:
                        return result
    finally:
        client.close()
    raise ValueError('unconfirmed session state')


def main(viewer, close):
    if not viewer:
        print('Anchor: dashboard unavailable. Run $csetup.', file=sys.stderr)
        return 1
    url, endpoint = viewer
    current = presence.current_alias(endpoint)
    if not current:
        print('Anchor: run this in the original Codex conversation.', file=sys.stderr)
        return 1
    try:
        result = observe(url, current)
        if close and result['current'] != 'disconnected':
            if not presence.disconnect(endpoint):
                raise ValueError('delivery failed')
            result = observe(url, current, 'disconnected')
        print(json.dumps(result))
        return 0
    except (OSError, HTTPException, ValueError):
        print('Anchor: session state unconfirmed. Check the dashboard version and restart '
              'the previous viewer after active work finishes.', file=sys.stderr)
        return 1
