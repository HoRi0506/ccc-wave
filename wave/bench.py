"""Selected reads, scoped replacements and replayable per-attempt checks."""
import os
from bench_scope import names

from bench_contract import patch, select
import bench_tests
from plan import require, load, save

READ = 'Choose files to read before editing, including relevant tests. Return {"read":["name.py"]} using only catalog entries.'
EDIT = (' You may replace only files listed in task.files and supplied in sources. '
        'The host tests your replacement in a fresh isolated copy with the read-only unittest modules. '
        'If given a test_report, correct the previous proposal against originals and return the full replacement.')


def catalog(task):
    return dict(task=task,catalog=names(task))


def packet(task, sources, response):
    chosen = select(response,names(task))
    require(set(chosen).intersection(task['files']), 'select a writable module')
    return dict(task=task,sources={k:sources[k] for k in chosen})


def inputs(request, raw, originals):
    task = request['task']
    files = patch(raw,request['sources'],task['files'])
    return {**originals,**files},task['tests']


def stopped(peers):
    return peers.cancel.is_set() or os.path.lexists(peers.folder/'STOP')


def check(peers, lane, turn, request, raw, originals):
    files, tests = inputs(request,raw,originals)
    outcome = bench_tests.run(files, tests, lambda: stopped(peers))
    record = bench_tests.report(files,tests,outcome)
    save(peers.folder/f'bench-{lane}-{turn}.json',record)
    return record


def replay(folder, used, lane, turn, request, raw, originals):
    path = folder/f'bench-{lane}-{turn}.json'
    record = load(path)
    files, tests = inputs(request,raw,originals)
    require(record == bench_tests.report(files,tests,record['outcome']), 'test mismatch')
    used.add(path)
    return record


def review(task, sources, candidate, report):
    data = dict(task=task,originals=sources,candidate=candidate)
    if report:
        data['test_report'] = report
    return data
