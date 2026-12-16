"""Bind explicit trust to the parent, ordered child receipts and staged project."""
from addition_queue import waiting
from combined_scope import inspect_tree
from completion import current, locked, persist
from extensions import branches, completed, latest
from plan import load, digest, require
from runner_lock import exclusive


def scope(folder, head, *, ready=True):
    from flow import bound
    snap, _ = bound(folder, head)
    current(folder, snap)
    require(not waiting(folder) and branches(folder), 'no settled additions')
    completed(folder, head)
    files, revisions = {}, []
    for path in [folder, *map(latest, branches(folder))]:
        result = load(path/'result.json')
        key = digest(result)
        if ready or path != folder:
            require(key == load(path/'integrated.json'), 'integration missing')
        require(result['state'] == 'reviewed_candidates' and not (path/'STOP').exists()
                and files.keys().isdisjoint(result['files']), 'invalid or overlapping integration')
        revisions.append([str(path.relative_to(folder)), load(path/'approved.json'), key])
        files.update(result['files'])
    root = snap['plan']['root']
    tree = inspect_tree(root, files)
    return root, files, tree, digest([head, revisions, tree]), revisions[0][2]


def preview(folder, head):
    with exclusive(folder), locked(folder):
        _, files, tree, pin, _ = scope(folder, head, ready=False)
        return dict(sha256=pin, files=sorted(files), tree=tree, model_calls=0)


def verify(folder, head):
    require(not waiting(folder), 'queued additions remain')
    if branches(folder):
        path = folder/'combined.json'
        require(path.is_file(), 'combined inspection missing')
        receipt = load(path)
        if isinstance(receipt, str) and (folder/'finished.json').exists():
            # Legacy delivery replay only, never authorize a fresh completion.
            completed(folder, head)
            files = {}
            for run in [folder, *map(latest, branches(folder))]:
                data = load(run/'result.json')
                require(digest(data) == load(run/'integrated.json') and not (run/'STOP').exists()
                        and files.keys().isdisjoint(data['files']), 'invalid prior integration')
                files.update(data['files'])
            require(receipt == digest([head, files]), 'legacy result drift')
            return
        require(receipt == dict(scope=scope(folder, head)[3]), 'combined scope changed')


def run(folder, head, expected):
    import checks
    with exclusive(folder), locked(folder):
        require(not (folder/'finished.json').exists(), 'already finished')
        root, files, tree, pin, _ = scope(folder, head)
        require(expected == pin, 'combined scope changed; review again')
        persist(folder/'combined.json', None)
        report = checks.run(root, list(files), files, expected_tree=tree)
        require(scope(folder, head)[3] == pin, 'combined inputs changed')
        if report['state'] == 'verified':
            persist(folder/'combined.json', dict(scope=pin))
        return report


def finish_set(folder, head, expected):
    from flow import finish, integrate
    import os
    path = folder/'combined.json'
    _, _, tree, pin, key = scope(folder, head, ready=False)
    require(pin == expected, 'combined scope changed; review again')
    if not os.path.lexists(folder/'integrated.json'):
        require(not os.path.lexists(folder/'testing.json'), 'inspect previous integration')
        integrate(folder, head, key, expected_tree=tree)
    if not path.exists() or load(path) != dict(scope=pin):
        require(not path.exists() or load(path) is not None, 'inspect previous combined check')
        report = run(folder, head, pin)
        if report['state'] != 'verified':
            return report
    return finish(folder, head, key, 'clear', expected_scope=pin)
