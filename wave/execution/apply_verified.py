"""Trusted local application of a verified integration result.

No model calls and no deployment. Applies reviewed UTF-8 text once through
apply_files.commit, which reserves backups, publishes, then runs the check.
"""

import os
from pathlib import Path


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _native_answer(name, *flags):
    """Optional native scalar; None on any unsupported or failed call."""
    try:
        from native_metrics import call
        value = call(name, *(1 if flag else 0 for flag in flags))
    except Exception:
        return None
    if type(value) is not int or value == -1:
        return None
    return value


def _original_ordinary(snap, plan):
    return (isinstance(plan, dict) and plan.get('mode') == 'code'
            and 'workbench' not in plan and 'extension' not in snap)


def _plain(snap, plan):
    """Exact dicts with exact str keys and an exact str or absent mode."""
    if type(plan) is not dict or type(snap) is not dict:
        return False
    if not all(type(key) is str for key in plan):
        return False
    if not all(type(key) is str for key in snap):
        return False
    mode = plan.get('mode')
    return mode is None or type(mode) is str


def _ordinary(snap, plan):
    """Ordinary code plan check; native answer never widens the Python rule."""
    if not _plain(snap, plan):
        return _original_ordinary(snap, plan)
    code = plan.get('mode') == 'code'
    workbench = code and 'workbench' in plan
    extension = code and not workbench and 'extension' in snap
    expected = code and not workbench and not extension
    answer = _native_answer('ccc_apply', code, workbench, extension)
    if answer is not None and answer == (1 if expected else 0):
        return answer == 1
    return expected


def _scope(folder, snap, plan, root):
    import addition_queue
    import extensions
    import runner_state
    _require(_ordinary(snap, plan), 'ordinary code run required')
    for marker in ('interrupted.json', 'combined.json', 'STOP'):
        _require(not os.path.lexists(folder / marker), 'run not applicable: ' + marker)
    _require(not runner_state.marker(folder), 'runner marker present')
    _require(not extensions.branches(folder), 'extension branches present')
    _require(not addition_queue.waiting(folder), 'additions waiting')
    _require(root.is_absolute() and root.is_dir(), 'project root')
    _require(not folder.resolve().is_relative_to(root.resolve()), 'run outside project')


def _verified(folder, head, result_hash):
    from plan import digest, load
    finished = load(folder / 'finished.json')
    _require(finished == dict(head=head, result=result_hash, status='verified'),
             'finished run not verified')
    _require(load(folder / 'integrated.json') == result_hash, 'integration mismatch')
    report = load(folder / 'checks.json')
    _require(isinstance(report, dict) and report.get('state') == 'verified',
             'checks not verified')
    result = load(folder / 'result.json')
    _require(isinstance(result, dict) and digest(result) == result_hash
             and result.get('state') == 'reviewed_candidates', 'result mismatch')
    files = result.get('files')
    _require(isinstance(files, dict) and files
             and all(isinstance(name, str) and isinstance(text, str)
                     for name, text in files.items()), 'result files')
    return result


def _unlinked(root, name):
    entry = root
    for part in name.split('/'):
        _require(part not in ('', '.', '..'), 'invalid path: ' + name)
        entry = entry / part
        _require(not entry.is_symlink(), 'linked path: ' + name)
    return entry


def _current(root, originals, creates):
    for name in creates:
        entry = _unlinked(root, name)
        _require(not os.path.lexists(entry), 'create target exists: ' + name)
    for name, text in originals.items():
        if name in creates:
            continue
        entry = _unlinked(root, name)
        _require(os.path.lexists(entry) and entry.is_file(), 'missing original: ' + name)
        _require(entry.read_bytes() == text.encode('utf-8'), 'original changed: ' + name)


def _checker(folder, root, originals):
    def check():
        import checks
        _require(not os.path.lexists(folder / 'STOP'), 'stopped before checks')
        report = checks.run(str(root), list(originals))
        _require(not os.path.lexists(folder / 'STOP'), 'stopped after checks')
        return isinstance(report, dict) and report.get('state') == 'verified'
    return check


def apply(folder, head, result_hash):
    """Publish a verified result for an ordinary code run."""
    import apply_files
    import completion
    import file_claim
    import flow
    import ownership
    import runner_lock
    _require(isinstance(head, str) and head and isinstance(result_hash, str)
             and result_hash, 'head and result hash required')
    folder = Path(folder)
    with runner_lock.exclusive(folder), completion.locked(folder):
        snap, originals = flow.bound(folder, head)
        completion.current(folder, snap)
        p = snap['plan']
        root = Path(p['root'])
        _scope(folder, snap, p, root)
        result = _verified(folder, head, result_hash)
        files = result['files']
        with file_claim.claim(p, 'integration'):
            _, again = flow.bound(folder, head)
            _require(again == originals, 'originals changed')
            flow.Peers(folder, snap['images'], flow.budget(p, snap['roles']),
                       True).verify(snap, originals, result)
            ownership.validate_owners(p['tasks'], snap['roles'], files)
            _require(set(files) <= set(originals), 'files outside originals')
            creates = set()
            for task in p['tasks']:
                creates |= set(task.get('create', []))
            _require(creates <= set(files), 'planned creates missing')
            _require(all(originals.get(name) == '' for name in creates),
                     'create originals must be empty')
            _current(root, originals, creates)
            return apply_files.commit(folder, root, originals, files, creates,
                                      _checker(folder, root, originals))
