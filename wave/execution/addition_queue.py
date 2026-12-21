"""FIFO admission for live additions. Only digests, never prompts, enter the index."""
import os
import re
import sys

from completion import current, locked, persist
from plan import digest, load, require, save
from queue_policy import slot_decision
from queue_display import publish
from resume_ticket import ticket_position


def index(parent):
    path = parent/'extensions.json'
    if not os.path.lexists(path):
        return 0, []
    data = load(path)
    if type(data) is int:
        require(1 <= data <= 8, 'invalid extension count')
        return data, []
    require(isinstance(data, dict) and set(data) == {'count','waiting'}, 'invalid queue')
    number, pending = data['count'], data['waiting']
    require(type(number) is int and 0 <= number <= 8 and isinstance(pending, list)
            and len(pending) + number <= 8
            and all(isinstance(k, str) and re.fullmatch('[a-f0-9]{64}', k) for k in pending)
            and len(set(pending)) == len(pending), 'invalid queue entries')
    return number, pending


def store(parent, number, pending):
    persist(parent/'extensions.json', dict(count=number, waiting=pending))


def waiting(parent):
    return index(parent)[1]


def cancel(parent, ticket):
    from session_scope import binding
    with locked(parent):
        snap = load(parent/'plan.json')
        current(parent, snap)
        require(binding(snap['plan'], parent) == snap['scope'] and snap['scope']['session'],
                'queue session changed')
        number, pending = index(parent)
        position = ticket_position(ticket, pending)
        if position < 0:  # unsupported types or duplicates keep plain list semantics
            require(ticket in pending, 'not queued')
            pending.remove(ticket)
        else:
            require(position > 0, 'not queued')
            del pending[position - 1]
        store(parent, number, pending)
        publish(parent, pending)
    return dict(state='withdrawn', ticket=ticket)


def can_start(parent, plan, active, rank):
    # Reserve one slot for the parent through final review. Multi-lane parents
    # may still dispatch more lanes until all candidate work has been collected.
    # Evaluation order matters: result.json (truth included), active, then STOP.
    single = len(plan['tasks']) == 1
    collected = False if single else bool((parent/'result.json').exists())
    occupied = 1 + int(active)
    stopped = (parent/'STOP').exists()
    return slot_decision(rank, occupied, single, collected, stopped)


def _handoff_allowed(parent, ticket, head, pending, inherited):
    """Accept only the front ticket with its current, well-formed generation."""
    front = pending[:1] == [ticket]
    valid = same = False
    if front:
        from queue_cleanup import candidate
        generation = candidate(parent, ticket, head, pending)
        valid = (type(generation) is str
                 and re.fullmatch('[0-9a-f]{32}', generation) is not None)
        same = (type(inherited) is tuple and len(inherited) == 2
                and all(type(value) is str for value in inherited)
                and inherited == (ticket, generation))
    expected = int(front and valid and same)
    # Only flags cross the optional native boundary, never tickets or paths.
    try:
        from native_metrics import call
        code = call('ccc_handoff_guard', int(front), int(valid), int(same))
    except Exception:
        return bool(expected)
    return bool(code) if type(code) is int and code == expected else bool(expected)


def attach(parent, child, enqueue, resume=False, watch_id=None, inherited=None):
    from queue_lease import lease
    from extensions import admission
    ticket = digest(child)
    with locked(parent):
        head, _ = admission(parent, child)
        count, pending = index(parent)
        require(resume or count + len(pending) < 8, 'extension limit')
        if inherited:
            require(_handoff_allowed(parent, ticket, head, pending, inherited),
                    'stale queue handoff')
        guard = lease(parent, ticket, head, pending, resume, watch_id)
    try:
        if resume:
            with locked(parent):
                from queue_handoff import remember
                pending = waiting(parent)
                require(ticket in pending, 'assignment withdrawn during recovery')
                remember(parent, ticket, child)
                publish(parent, pending, ticket, child['titles'][2], recovered=True)
            print('queue owner restored', file=sys.stderr, flush=True)
        return _attach(parent, child, enqueue, ticket, head, resume)
    finally:
        guard.close()


def _attach(parent, child, enqueue, ticket, expected_head, registered):
    from extensions import admission, latest, reserve
    from queue_supervisor import await_slot
    from assigned_run import recheck
    while True:
        with locked(parent):
            head, plan = admission(parent, child)
            require(head == expected_head, "parent changed while waiting")
            count, pending = index(parent)
            if registered:
                require(ticket in pending, 'queued assignment withdrawn or already started')
            if ticket not in pending:
                require(count + len(pending) < 8, 'extension limit')
                require(enqueue or not pending, 'queued assignments have priority')
                pending.append(ticket)
            elif not enqueue:
                raise ValueError('queued assignments have priority')
            rank = pending.index(ticket)
            if count:
                base = parent/f'addition-{count}'
            active = count and not (latest(base)/'finished.json').is_file()
            state = can_start(parent, plan, active, rank)
            if state == 'start':
                roles, originals = recheck(child)
                require(roles == child['roles'] and digest(originals) == child['originals'],
                        'queued assignment changed')
                target = reserve(parent, child, head, plan)
                save(parent/('.queue-' + ticket)/'admitted.json', target.name)
                store(parent, count+1, pending[1:])
                publish(parent, pending[1:])
                return target
            require(enqueue and state == 'wait', 'extension busy or stopped')
            if not registered:
                if ticket not in waiting(parent):
                    from queue_handoff import remember
                    remember(parent, ticket, child)
                    store(parent, count, pending)
                publish(parent, pending, ticket, child['titles'][2])
                print('queued', ticket, 'position', rank + 1, file=sys.stderr, flush=True)
                registered = True
        await_slot(parent, ticket, head)
