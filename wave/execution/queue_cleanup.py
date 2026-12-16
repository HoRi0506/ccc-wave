"""Withdraw reviewed orphan tickets only. Never delete execution evidence."""
import os
import re

from addition_queue import index, store
from completion import current, locked
from plan import digest, load, require
from queue_display import publish
from queue_lease import state
from recovery_policy import removable
from session_scope import binding


def watcher_active(pid):
    # A recycled PID can only defer withdrawal. Never signal or terminate a task.
    if pid is None:
        return False
    if type(pid) is not int or not 1 < pid <= 2147483647:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def candidate(parent, ticket, head, pending):
    status = state(parent, ticket, head, pending)
    if status != 'recoverable':
        return None
    path = parent/('.queue-' + ticket)
    try:
        record = load(path/'registration.json')
        if not isinstance(record, dict) or not isinstance(record.get('generation'), str):
            return None
        if not re.fullmatch('[a-f0-9]{32}', record['generation']):
            return None
        watch = load(path/'watch.json')
        if (watch is None) != (record['watcher'] is None):
            return None
        if removable(status, watcher_active(record['watcher'])):
            return record['generation']
    except (OSError, ValueError, KeyError):
        pass
    return None


def cleanup(parent, expected=None):
    with locked(parent):
        snap = load(parent/'plan.json')
        current(parent, snap)
        head = digest(snap)
        require(snap['scope']['session'] and binding(snap['plan'], parent) == snap['scope']
                and head == load(parent/'reserved.json'), 'queue scope changed')
        count, pending = index(parent)
        inherited = snap.get('queue_order', [])
        generations = [None if key in inherited else candidate(parent, key, head, pending)
                       for key in pending]
        ranks = [i for i, item in enumerate(generations, 1) if item]
        sha = digest([str(parent), head, count, pending, generations])
        if expected is None:
            return dict(state='preview', positions=ranks, sha256=sha, waiting=len(pending))
        require(sha == expected and ranks, 'queue changed or no orphan tickets')
        kept = [key for key, item in zip(pending, generations) if item is None]
        store(parent, count, kept)
        publish(parent, kept)
        return dict(state='withdrawn', positions=ranks, waiting=len(kept))
