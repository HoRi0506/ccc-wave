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
        result.update(reason='runner_exit',resumed=False)
    return result


def reserve(folder, snapshot):
    from completion import locked
    with locked(folder):
        return _reserve(folder, snapshot)


def _reserve(folder, snapshot):
    previous, frame, target = inspect_run(folder)
    require('assignment' not in previous or 'assignment' in snapshot,
            'replan with an assignment table')
    require(eligible(previous, snapshot, frame), 'session, project, mode or request changed')
    snapshot.update(revision=frame['revision'] + 1, previous_head=digest(previous))
    target.mkdir(mode=0o700)
    return target
