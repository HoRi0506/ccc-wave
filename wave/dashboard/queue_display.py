"""Best-effort queue projection. Never authorize work from viewer state."""
import os
import socket

from completion import persist
from plan import load, encode


def publish(parent, pending, ticket=None, title=None, recovered=False):
    # Called under the parent's lock. Keep public labels separate from admission.
    try:
        path = parent/'queue-view.json'
        old = load(path) if path.exists() else {}
        labels = old.get('labels', {})
        if ticket:
            if recovered:
                locale = load(parent/'frame.json').get('pulse', {}).get('locale')
                prefix = {'ko': '복구', 'ja': '復帰'}.get(locale, 'Resumed')
                title = (prefix + ' ' + (title or 'Additional task'))[:24].rstrip()
            labels[ticket] = title
        if not pending and not old:
            return
        labels = {key: labels.get(key) or 'Additional task' for key in pending}
        version = old.get('version', 0) + 1
        persist(path, dict(labels=labels, version=version))
        endpoint = os.getenv('CCC_LIVE_SOCKET')
        if not endpoint:
            return
        frame = load(parent/'frame.json')
        from cgo_live import request_id
        from recovery import identity
        base, revision = identity(parent, load(parent/'plan.json'))
        if frame['demo'] or request_id(base, endpoint) != frame['id']:
            return
        packet = dict(queue=frame['id'], revision=revision, session=frame['session'],
                      version=version, labels=list(labels.values()))
        raw = encode(packet)
        if len(raw) <= 2048:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
                channel.setblocking(False)
                channel.sendto(raw, endpoint)
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return
