"""Move only private, unclaimed FIFO registrations into an approved retry."""
from pathlib import Path

from addition_queue import index, store
from completion import locked, persist
from handoff_order import matches
from plan import digest, load, require
from queue_cleanup import candidate
from queue_display import publish
from queue_lease import lease, state


def remember(parent, key, child, origin=None):
    # The assignment contains instructions and hashes, never the source file bodies.
    path = parent/('.queue-' + key)
    generation = load(path/'registration.json')['generation']
    persist(path/'handoff.json', dict(generation=generation, child=child, origin=origin))


def eligible_queue(parent, head):
    """Called with the parent locked. One unsafe entry holds the entire queue."""
    from assigned_run import recheck
    from extensions import footprint
    count, pending = index(parent)
    if count or not pending:
        return []
    previous = load(parent/'plan.json')
    # A live queue listener can only wake and recheck admission under this lock.
    # An interrupted parent can never admit again. Never transfer a started job.
    require(load(parent/'interrupted.json')['head'] == head == digest(previous)
            and load(parent/'reserved.json') == head, 'parent is not frozen')
    targets = footprint(previous['plan'])
    children = []
    for key in pending:
        if state(parent, key, head, pending) not in ('waiting', 'recoverable'):
            return []
        path = parent/('.queue-' + key)
        registration = load(path/'registration.json')
        generation = registration['generation']
        if not isinstance(generation, str) or len(generation) != 32:
            return []
        packet = load(path/'handoff.json')
        child = packet['child']
        if packet['generation'] != generation or digest(child) != key:
            return []
        plan = child['plan']
        if (child['scope'] != previous['scope'] or child['images'] != previous['images']
                or plan['root'] != previous['plan']['root'] or len(plan['tasks']) != 1
                or plan.get('workbench') or 'extension' in child):
            return []
        roles, originals = recheck(child)
        files = footprint(plan)
        if roles != child['roles'] or digest(originals) != child['originals'] or targets & files:
            return []
        targets.update(files)
        children.append(child)
    return children if matches(pending, [digest(c) for c in children]) else []


def restore(target, snapshot, children):
    # Before plan.json is exposed, so a partial restore cannot admit any work.
    head = digest(snapshot)
    for key, child in zip(snapshot['queue_order'], children):
        with lease(target, key, head, [], False):
            remember(target, key, child, snapshot['previous_head'])
    store(target, 0, snapshot['queue_order'])


def show_queue(folder):
    with locked(folder):
        pending = index(folder)[1]
        for key in pending:
            packet = load(folder/('.queue-' + key)/'handoff.json')
            publish(folder, pending, key, packet['child']['titles'][2], recovered=True)


def dispatch_next(folder, head):
    """One new approval per addition. Never test, apply or finish on its behalf."""
    from flow import bound, go, ready
    from extensions import completed
    with locked(folder):
        snap, _ = bound(folder, head)
        order = snap.get('queue_order', [])
        require(snap.get('automatic_recovery') and (folder/'result.json').is_file(),
                'expected recovered parent candidates')
        completed(folder, head)
        pending = index(folder)[1]
        remaining = [key for key in order if key in pending]
        if not remaining:
            return dict(state='drained')
        require(matches(pending[:len(remaining)], remaining), 'queue order changed')
        key = remaining[0]
        path = folder/('.queue-' + key)
        generation = candidate(folder, key, head, pending)
        packet = load(path/'handoff.json')
        child = packet['child']
        require(generation and generation == packet['generation'] and digest(child) == key
                and packet.get('origin') == snap['previous_head'],
                'queue registration changed')
        record = child['assignment']
        draft = record['draft']
    approval = ready(record['source'], folder, assignment=(draft, draft['sha256']),
                     extend=True, enqueue=True, resume_queue=True,
                     inherited=(key, generation))
    run = Path(approval['run'])
    return dict(go(run, approval['head']), run=str(run), head=approval['head'])
