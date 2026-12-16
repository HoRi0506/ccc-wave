"""Attach independent, separately approved work to an open assigned request."""
import os
from pathlib import Path

from completion import current, locked, persist
from plan import digest, load, require
from recovery import identity


def footprint(plan):
    root = Path(plan['root'])
    return {(info.st_dev, info.st_ino) for task in plan['tasks']
            for key in ('files', 'tests', 'context') for name in task.get(key, [])
            for info in [(root / name).stat()]}


def branches(parent):
    index = parent/'extensions.json'
    if not os.path.lexists(index):
        return []
    count = load(index)
    require(type(count) is int and 1 <= count <= 8, 'invalid extension index')
    return [parent/f'addition-{n}' for n in range(1, count+1)]


def latest(folder):
    path = folder
    for n in range(2, 256):
        candidate = folder/f'revision-{n}'
        if not os.path.lexists(candidate):
            break
        path = candidate
    require(path.resolve() == path, 'linked extension')
    return path


def completed(parent, head):
    """A parent cannot report clear before all added assignments are verified."""
    from flow import bound
    paths = []
    for base in branches(parent):
        path = latest(base)
        require((path/'finished.json').is_file(), 'additional assignment still open')
        receipt = load(path/'finished.json')
        child, _ = bound(path, receipt['head'])
        require(child.get('extension') == head and receipt['status'] == 'verified'
                and receipt['result'] == digest(load(path/'result.json')) == load(path/'integrated.json'),
                'additional assignment not verified')
        paths.append(child['plan'])
    return paths


def attach(parent, child):
    from flow import bound
    from runner_state import observe
    with locked(parent):
        head = load(parent/'reserved.json')
        previous, _ = bound(parent, head)
        current(parent, previous)
        plan = previous['plan']
        require(not plan.get('workbench') and not child['plan'].get('workbench'), 'isolated workbench')
        require('assignment' in previous and 'extension' not in previous
                and child['scope'] == previous['scope'] and child['scope']['session']
                and child['plan']['root'] == plan['root'], 'expected same assigned project and session')
        require(not any(os.path.lexists(parent/k) for k in ('finished.json','STOP','interrupted.json'))
                and not any(row[3] in ('anchor','failed') for row in load(parent/'frame.json')['rows']),
                'parent stopped or closed')
        require(observe(parent) != 'interrupted', 'parent interrupted')
        require(len(plan['tasks']) == 1 or (parent/'result.json').is_file(),
                'parallel slots busy; collect parent candidates first')
        others = completed(parent, head)
        require(len(others) < 8 and len(child['plan']['tasks']) == 1, 'extension limit')
        targets = footprint(child['plan'])
        require(all(targets.isdisjoint(footprint(p)) for p in [plan, *others]),
                'overlapping scope; collect and replan')
        child['extension'] = head
        number = len(others)+1
        target = parent/f'addition-{number}'
        target.mkdir(mode=0o700)
        persist(parent/'extensions.json', number)
        return target


def check_parent(folder, snap):
    parent = identity(folder, snap)[0].parent
    previous = load(parent/'plan.json')
    current(parent, previous)
    require(snap['extension'] == digest(previous) == load(parent/'reserved.json')
            and snap['scope'] == previous['scope']
            and not (parent/'STOP').exists(), 'parent changed or stopped')
    return identity(parent, previous)


def retry(folder, old, new):
    if 'extension' in old:
        check_parent(folder, old)
        require(not new['plan'].get('workbench') and len(new['plan']['tasks']) == 1 and
                footprint(old['plan']) == footprint(new['plan']), 'extension scope changed')
        new['extension'] = old['extension']
    elif branches(folder):
        completed(folder, digest(old))


def status(folder):
    from run_events import snapshot
    return [dict(run=str(path), **snapshot(path)) if (path/'plan.json').is_file()
            and (path/'frame.json').is_file() else dict(run=str(path),runner='starting')
            for path in map(latest, branches(folder))]
