"""Check the loopback viewer without sending keys or calling providers."""
from http.client import HTTPConnection, HTTPException
import os
import re
import sys
from pathlib import Path


def probe(port=49364):
    client = HTTPConnection('127.0.0.1',port,timeout=1)
    try:
        client.request('GET','/')
        with client.getresponse() as response:
            if response.status != 200:
                return 'unknown'
            body = response.read(4096)
            if b'<title>CCC' not in body:
                return 'unknown'
            version = re.search(rb'<meta name="ccc-dashboard" content="([0-9.]{1,24})">',body)
            return version[1].decode() if version else 'legacy'
    except (OSError, HTTPException):
        return 'unavailable'
    finally:
        client.close()


def compatibility_titles(values,endpoint):
    if not endpoint or not any(re.search('[a-zA-Z0-9]',v) for v in values):
        return values
    if endpoint != os.getenv('CCC_AUTO_VIEW_ENDPOINT') or probe() in ('0.0.7', '0.0.8', '0.0.9', '0.0.10', '0.0.11', '0.0.12', '0.0.13', '0.0.14', '0.0.15', '0.0.16'):
        return values
    # Older servers reject the entire frame on one unsupported label.
    from public_labels import captions
    print('dashboard: restart viewer for mixed-language titles',file=sys.stderr)
    return captions('|'.join(values),parallel=bool(values[-1]))


def supported(version):
    return version in ('0.0.9','0.0.10','0.0.11','0.0.12','0.0.13','0.0.14','0.0.15','0.0.16')


def diagnose():
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from dashboard import shared_viewer
    viewer = shared_viewer()
    version = probe() if viewer else 'offline'
    if supported(version):
        print(f'Live Flow: {version} (HTTP and local socket available)')
    elif version=='offline':
        print('Live Flow: offline or not configured. Run ccc-wave dashboard.')
    else:
        print('Live Flow: incompatible or unconfirmed. Finish work and restart the viewer.')
    if not (os.getenv('CODEX_THREAD_ID') or os.getenv('CCC_SESSION_ID') or '').strip():
        print('Session: unavailable in this shell. Run $csetup in the Codex conversation.')
    print('Model responses and end-to-end delivery were not tested.')


if __name__ == '__main__':
    diagnose()
