"""Best-effort queue projection. Never authorize work from viewer state."""
import os
import re
import socket

from completion import persist
from plan import load, encode


_TICKET = re.compile('[a-f0-9]{64}')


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


def _valid_view(view):
    if type(view) is not dict or set(view) != {'labels', 'version'}:
        return False
    labels, version = view['labels'], view['version']
    return (type(version) is int and version > 0 and type(labels) is dict
            and all(_TICKET.fullmatch(key) and type(title) is str and title
                    for key, title in labels.items()))


def reconcile(parent, pending):
    """Republish a valid view left behind by a stop between store and publish.

    Called under the parent's lock, which is not taken again here. Only the view
    may change. Anything unverified leaves it as it was for a later query.
    """
    try:
        path = parent/'queue-view.json'
        if not path.exists():
            return
        view = load(path)
        # Persisted key order is not queue order, so compare membership only.
        if not _valid_view(view) or set(view['labels']) == set(pending):
            return
        from completion import current
        from plan import digest
        from session_scope import binding
        snap = load(parent/'plan.json')
        current(parent, snap)
        if (not snap['scope']['session']
                or binding(snap['plan'], parent) != snap['scope']
                or load(parent/'reserved.json') != digest(snap)):
            return
        publish(parent, pending)
    except Exception:
        # Display repair is optional: no failure in it may break a status query,
        # including queries of an empty queue that need no plan or session.
        return
