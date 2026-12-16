"""Return a verified checkpoint to the orchestrator without invoking any provider."""
import os

from child_watch import outstanding
from completion import current, locked
from execution_check import check
from extensions import branches, latest
from flow import bound, budget
from peers import Peers
from plan import digest, load, require, save
from runner_lock import exclusive
from runner_state import marker, observe, reclaim


def checkpoint(folder, snap, originals, phase, frame):
    calls = frame['calls']
    require(type(calls) is int and 0 < calls <= budget(snap['plan'], snap['roles']),
            'invalid execution count')
    path = folder/'result.json'
    if phase == 'go' and not os.path.lexists(path):
        candidate, _, _ = check(folder, snap, originals, dict(files={}), calls, True, only=1)
        result = dict(state='reviewed_candidates', files=candidate['files'])
    else:
        result = load(path)
    require(set(result) == {'state','files'} and result['state']=='reviewed_candidates',
            'missing reviewed candidate')
    key = digest(result)
    if phase == 'go':
        require(not any(os.path.lexists(folder/name) for name in
                    ('testing.json','checks.json','integrated.json')), 'integration already started')
        check(folder, snap, originals, result, calls, True)
        if not os.path.lexists(path):
            save(path,result)
        return key, 'finish-trusted'
    require(phase == 'integration' and load(folder/'testing.json') == key
            and load(folder/'integrated.json') == key, 'incomplete integration')
    check(folder, snap, originals, result, calls)
    return key, 'finish'


def open_addition(parent, head):
    previous, _ = bound(parent,head)
    current(parent,previous)
    require(previous.get('assignment') and 'extension' not in previous
            and load(parent/'reserved.json') == head
            and not any(os.path.lexists(parent/name) for name in
                        ('STOP','finished.json','interrupted.json'))
            and observe(parent) != 'interrupted'
            and not any(r[0]=='result' and r[3] in ('anchor','failed')
                        for r in load(parent/'frame.json')['rows']), 'parent not open')
    items = branches(parent)
    require(items, 'no assigned addition')
    return latest(items[-1])


def resume(parent, head, watched=None):
    # The parent lock excludes admission of another branch while selecting the tip.
    with locked(parent):
        folder = open_addition(parent, head)
        snap = load(folder/'plan.json')
        require(snap.get('extension') == head and snap.get('assignment')
                and len(snap['roles']) == 1 and not snap['plan'].get('workbench'),
                'invalid addition')
        if watched is not None:
            watch_id, pid = watched
            record = marker(folder) or load(folder/'interrupted.json')
            require(record['pid'] == pid and record['phase'] == 'go'
                    and load(folder/'queue-watch.json') == dict(watch=watch_id, head=digest(snap)),
                    'different queue owner')
        require(observe(folder) != 'running', 'addition still running')
        reclaim(folder)
        with exclusive(folder), locked(folder):
            return restore(folder, digest(snap))


def restore(folder, head):
    snap, originals = bound(folder, head)
    current(folder,snap)
    require(not marker(folder) and not outstanding(folder)
            and not any(os.path.lexists(folder/name) for name in ('STOP','finished.json'))
            and load(folder/'reserved.json') == head, 'addition not recoverable')
    path = folder/'interrupted.json'
    record = load(path)
    frame = load(folder/'frame.json')
    require(record['head'] == head and not frame['demo']
            and frame['revision'] == snap.get('revision',1)
            and frame.get('pulse',{}).get('interruption') in (1,2)
            and [r[3] for r in frame['rows'] if r[0]=='result'] == ['anchor'],
            'missing interruption evidence')
    gap = None
    if record['phase']=='go' and not os.path.lexists(folder/'result.json'):
        from review_gap import inspect_gap
        gap = inspect_gap(folder,snap,originals,frame)
    peers = Peers(folder,snap['images'],budget(snap['plan'],snap['roles']),True)
    peers.live.data['pulse'].pop('interruption',None)
    peers.live.data['pulse']['reason'] = 'none'
    archive = folder/('resumed-'+record['phase']+'.json')
    require(not os.path.lexists(archive), 'checkpoint already used')
    if gap and gap[0]=='saved':
        peers.event('review','verified',1,snap['roles'][0][1])
    pending = gap and gap[0]=='unsent'
    if not pending:
        key, action = checkpoint(folder,snap,originals,record['phase'],frame)
    peers.event('result','running')
    os.rename(path,archive)
    if pending:
        return dict(state='review_pending', run=str(folder), head=head,
                    candidate_hash=digest(gap[1]), next_action='review-addition', model_calls=0)
    return dict(state='resumed', run=str(folder), head=head, result_hash=key,
                next_action=action, model_calls=0)
