"""Bind an explicit trusted integration check to the complete set of candidates."""
from addition_queue import waiting
from completion import current, locked, persist
from extensions import branches, completed, latest
from plan import load, digest, require
from runner_lock import exclusive


def bundle(folder, head):
    from flow import bound
    snap, _ = bound(folder, head)
    current(folder, snap)
    completed(folder, head)
    files = {}
    for path in [folder, *map(latest, branches(folder))]:
        result = load(path/'result.json')
        require(digest(result) == load(path/'integrated.json')
                and not (path/'STOP').exists() and files.keys().isdisjoint(result['files']),
                'invalid or overlapping integration')
        files.update(result['files'])
    return snap['plan']['root'], files


def verify(folder, head):
    require(not waiting(folder), 'queued additions remain')
    if branches(folder):
        _, files = bundle(folder, head)
        require((folder/'combined.json').is_file()
                and load(folder/'combined.json') == digest([head, files]),
                'run test-additions-trusted on the reviewed set')


def run(folder, head):
    import checks
    with exclusive(folder), locked(folder):
        require(not waiting(folder) and branches(folder) and not (folder/'finished.json').exists(), 'no open additions')
        root, files = bundle(folder, head)
        persist(folder/'combined.json', None)
        report = checks.run(root, list(files), files)
        require(bundle(folder, head) == (root, files), 'combined inputs changed')
        if report['state'] == 'verified':
            persist(folder/'combined.json', digest([head, files]))
        return report
