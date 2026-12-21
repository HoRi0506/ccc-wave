"""Move only private, unclaimed FIFO registrations into an approved retry."""
from pathlib import Path

from addition_queue import index, store
from completion import locked, persist
from handoff_order import matches
from plan import digest, load, require
from queue_cleanup import candidate
from queue_display import publish
from queue_lease import lease, state

try:
    from native_metrics import call as _native_call
except Exception:  # Optional accelerator; Python remains authoritative.
    _native_call = None


def _checked_native(symbol, expected, *arguments):
    """Use only an exact native int agreeing with the independent Python result."""
    if _native_call is None:
        return expected
    try:
        verdict = _native_call(symbol, *arguments)
    except Exception:  # Optional helper failures retain the Python decision.
        return expected
    return verdict if type(verdict) is int and verdict == expected else expected


def _queue_position(order, pending):
    """Return a validated 1-based position, 0 when drained, or None for legacy order."""
    if (type(order) is not list or not 1 <= len(order) <= 8
            or not all(type(key) is str for key in order)
            or not matches(order, order)):
        return None
    mask = sum(1 << position for position, key in enumerate(order) if key in pending)
    expected = next((position + 1 for position in range(len(order))
                     if mask & (1 << position)), 0)
    return _checked_native('ccc_queue_next', expected, len(order), mask)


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
    # Validate the entire transfer before acquiring leases or writing staging data.
    order = snapshot.get('queue_order', [])
    count = len(order) if type(order) is list else 0
    matched = type(order) is list and matches(order, [digest(c) for c in children])
    children_count = len(children)
    expected = int(1 <= count <= 8 and count == children_count and matched)
    require(_checked_native('ccc_restore_guard', expected, count, children_count,
                            int(matched)) == 1, 'queue restore mismatch')
    # Before plan.json is exposed, so a partial restore cannot admit any work.
    head = digest(snapshot)
    for key, child in zip(order, children):
        with lease(target, key, head, [], False):
            remember(target, key, child, snapshot['previous_head'])
    store(target, 0, order)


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
        position = _queue_position(order, pending)
        if not remaining:
            return dict(state='drained')
        require(matches(pending[:len(remaining)], remaining), 'queue order changed')
        key = remaining[0] if position is None else order[position - 1]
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
