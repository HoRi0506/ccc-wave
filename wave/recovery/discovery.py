"""Private, advisory pointers to assigned runners. Never resume or launch work here."""
import os
from pathlib import Path
import stat

from completion import persist
from plan import digest, load, require
from recovery import identity
from recovery_choice import choose
from session_scope import active, allowed, binding, location, session

INVALID = (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError)


def directory(root, create=False):
    key = digest([session(), str(root)])
    path = location(create).parent / ('runners-' + key)
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    if os.path.lexists(path):
        private(path, True)
    return path


def private(path, folder=False):
    info = path.lstat()
    kind = stat.S_ISDIR(info.st_mode) if folder else (
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    require(kind and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            'unsafe recovery record')


def pointer(base, folder):
    return base / (digest(str(folder)) + '.json')


def remember(folder, snap):
    try:
        if not session() or 'assignment' not in snap or snap['plan']['mode'] != 'code':
            return None
        root = Path(snap['plan']['root']).resolve(strict=True)
        base = directory(root, True)
        info = root.stat()
        record = dict(run=str(folder), head=digest(snap), project=[info.st_dev, info.st_ino])
        path = pointer(base, folder)
        persist(path, record)
        if snap.get('revision', 1) > 1:
            n = snap['revision'] - 1
            previous = folder.parent if n == 1 else folder.parent / f'revision-{n}'
            pointer(base, previous).unlink(missing_ok=True)
        return path
    except INVALID:
        # Index availability must not change execution or release a lock.
        return None


def inspect(path, root):
    from runner_state import marker, observe
    from child_watch import outstanding
    private(path)
    row = load(path)
    folder = Path(row['run'])
    info = root.stat()
    require(folder.is_absolute() and folder.resolve() == folder
            and pointer(path.parent, folder) == path
            and row['project'] == [info.st_dev, info.st_ino], 'stale pointer')
    if not folder.exists():
        return dict(state='done')
    private(folder, True)
    snap = load(folder/'plan.json')
    base, revision = identity(folder, snap)
    require(row['head'] == digest(snap) and 'assignment' in snap
            and snap['plan']['mode'] == 'code' and snap['plan']['root'] == str(root)
            and snap['scope'] == binding(snap['plan'], folder), 'different request')
    if any(os.path.lexists(p) for p in (base/f'revision-{revision+1}', base/'STOP',
                                      folder/'STOP', folder/'finished.json')):
        return dict(state='done')
    evidence = marker(folder)
    state = observe(folder)
    if evidence is None and (folder/'interrupted.json').exists():
        evidence = load(folder/'interrupted.json')
        state = 'interrupted'
    require(evidence and evidence['head'] == row['head']
            and evidence['phase'] in ('ready','go','integration')
            and state in ('running','interrupted'), 'unstable runner')
    waiting = state == 'running' or outstanding(folder)
    return dict(state='active' if waiting else 'interrupted', run=str(folder),
                phase=evidence['phase'], revision=revision,
                next_action='status' if waiting else 'recover')


def check_selected(project, token):
    from recovery_preview import preview
    from run_events import snapshot
    report = discover(project, token)
    if report['state'] != 'found':
        return report
    item = report['candidates'][report['selected']]
    folder = Path(item['run'])
    summary = preview(snapshot(folder))
    if summary and summary['revision'] == item['revision'] and discover(project, token) == report:
        return dict(state='observed', phase=item['phase'], token=token,
                    summary=summary, model_calls=0)
    return dict(state='anchor', reason='runner changed', model_calls=0)


def discover(project, token=None):
    require(session(), 'missing session')
    root = Path(project).resolve(strict=True)
    require(root.is_dir(), 'expected project folder')
    allowed(root, active())
    base = directory(root)
    items = []
    if base.exists():
        for path in base.iterdir():
            if path.suffix != '.json':
                continue
            if len(items) >= 64:
                return dict(state='anchor', reason='too many records', model_calls=0)
            try:
                item = inspect(path, root)
                if item['state'] != 'done':
                    frame_path = Path(item['run']) / 'frame.json'
                    if os.path.lexists(frame_path):
                        frame = load(frame_path)
                        require(frame['revision'] == item['revision'] and frame['demo'] is False,
                                'unexpected frame')
                        item['token'] = f"{frame['id']}:{item['revision']}"
                items.append(item)
            except INVALID:
                items.append(dict(state='unknown'))
    candidates = [item for item in items if item['state'] != 'done']
    if token is None:
        selected = choose([item['state'] for item in candidates])
    else:
        from recovery_target import match_target
        selected = match_target(candidates, token)
        if selected is None:
            return dict(state='anchor', reason='target missing, active or ambiguous',
                        selected=None, model_calls=0)
    state = 'found' if selected is not None else ('inspect' if candidates else 'empty')
    return dict(state=state, candidates=candidates, selected=selected, model_calls=0)
