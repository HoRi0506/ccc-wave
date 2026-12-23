"""Collect a terminal run for explicit replanning without inheriting approval."""
import os

from plan import digest, load, require
from request_history import eligible
from session_scope import binding


def identity(folder, snapshot):
    revision = snapshot.get('revision', 1)
    require(type(revision) is int and 1 <= revision <= 255, 'invalid revision')
    if revision == 1:
        return folder, revision
    require(folder.name == f'revision-{revision}', 'invalid revision folder')
    return folder.parent, revision


def inspect_run(folder):
    previous = load(folder/'plan.json')
    root, number = identity(folder, previous)
    frame = load(folder/'frame.json')
    require(previous['scope'] == binding(previous['plan'], folder)
            and eligible(previous, previous, frame), 'expected a held request in this session')
    require(not any(os.path.lexists(p/'STOP') for p in (root, folder)), 'request stopped')
    target = root/f'revision-{number + 1}'
    require(not os.path.lexists(target), 'request already revised; inspect latest run')
    return previous, frame, target


def addition_hold(folder):
    """Explain a blocked revision without deleting or reassigning extra work."""
    from addition_queue import index
    from completion import locked
    with locked(folder):
        count, pending = index(folder)
        if not count and not pending:
            return None
        action = 'queue-clean-preview'
        if count:
            from extensions import branches, latest
            # Presence only selects guidance. Replanning still validates each receipt.
            closed = all((latest(base)/'finished.json').is_file() for base in branches(folder))
            if not closed:
                action = 'collect_additions'
            elif not pending:
                action = 'verify_additions'
        return dict(admitted=count, queued=len(pending), next_action=action)


def recover(folder):
    from runner_state import reclaim
    reclaim(folder)
    previous, frame, target = inspect_run(folder)
    artifacts = []
    for stage, lane, turn, status, *_ in frame['rows']:
        if stage not in ('odyssey', 'confirm', 'work', 'review', 'final'):
            continue
        suffix = '-repair' if turn and stage in ('work','review') else ''
        name = f'{stage}-{lane}{suffix}.json'
        if (folder/name).is_file():
            artifacts.append(dict(stage=stage, lane=lane, status=status, receipt=name))
    result = dict(state='held', revision=frame['revision'], next_run=str(target),
                receipts=artifacts, local_results=[name for name in ('result.json', 'checks.json')
                if (folder/name).is_file()])

    if (folder/'interrupted.json').exists():
        from child_watch import outstanding
        additions = reclaim_additions(folder, previous)
        if additions:
            result['addition_states'] = additions
        remaining = outstanding(folder)
        result.update(reason='runner_exit',resumed=False,children_remaining=remaining)
        if remaining:
            result.pop('next_run')
        elif frame.get('pulse',{}).get('interruption')==2:
            refresh_interruption(folder,previous)
        if not remaining:
            hold = addition_hold(folder)
            if hold:
                result.pop('next_run', None)
                result['addition_hold'] = hold
    return result


def refresh_interruption(folder, snap):
    from completion import locked, current
    from flow import budget
    from peers import Peers
    with locked(folder):
        current(folder,snap)
        peers = Peers(folder,snap['images'],budget(snap['plan'],snap['roles']))
        peers.live.data['pulse']['interruption'] = 1
        peers.event('result','anchor')


def reserve(folder, snapshot, recovery_head=None):
    from completion import locked
    with locked(folder):
        return _reserve(folder, snapshot, recovery_head)


def _reserve(folder, snapshot, recovery_head=None):
    previous, frame, target = inspect_run(folder)
    from child_watch import outstanding
    require(not outstanding(folder), 'provider still running; recover after exit')
    require('assignment' not in previous or 'assignment' in snapshot,
            'replan with an assignment table')
    require(eligible(previous, snapshot, frame), 'session, project, mode or request changed')
    from addition_queue import waiting
    children = []
    if waiting(folder):
        require(recovery_head is not None, 'withdraw queued additions before replanning')
        from queue_handoff import eligible_queue
        children = eligible_queue(folder, recovery_head)
        require(children, 'queue ownership changed; inspect pending additions')
    from extensions import retry
    retry(folder, previous, snapshot)
    from carry_io import inspect
    reuse = inspect(folder,previous,frame,snapshot)
    if recovery_head is not None:
        from auto_recovery import check_retry
        check_retry(folder, previous, frame, reuse, recovery_head)
        snapshot['automatic_recovery'] = True
    if reuse:
        snapshot['assignment']['carry'] = reuse[0]
    snapshot.update(revision=frame['revision'] + 1, previous_head=digest(previous))
    if children:
        import tempfile
        from pathlib import Path
        from queue_handoff import restore
        snapshot['queue_order'] = [digest(child) for child in children]
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp)/'queue'
            staged.mkdir(mode=0o700)
            restore(staged, snapshot, children)
            staged.rename(target)
    else:
        target.mkdir(mode=0o700)
    return target


def reclaim_additions(parent, previous):
    """Reclaim interrupted direct children only. Never inherit their approvals."""
    from extensions import branches, latest
    from runner_state import observe, reclaim
    from run_events import snapshot
    reports = []
    for number, base in enumerate(branches(parent), 1):
        path = latest(base)
        if not (path/'plan.json').is_file():
            reports.append(dict(position=number, runner='starting'))
            continue
        child = load(path/'plan.json')
        require(child.get('extension') == digest(previous)
                and child['scope'] == previous['scope']
                and child['plan']['root'] == previous['plan']['root'],
                'different additional assignment')
        if observe(path) == 'interrupted':
            reclaim(path)
        if not (path/'frame.json').is_file():
            reports.append(dict(position=number, runner='starting'))
            continue
        state = snapshot(path)
        reports.append(dict(position=number, runner=state['runner'],
                            children_remaining=state['children_remaining'],
                            result=state['result']))
    return reports
