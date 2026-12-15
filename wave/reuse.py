"""Carry a single peer-approved lane into a fresh, independently approved retry."""
import os

from child_watch import outstanding
from dependencies import schedule
from plan import digest, load, require
from recovery import identity
from request_history import eligible
from reuse_rule import select_lane


def same_contract(before, after, lane):
    for key in ('scope','roles','originals','images','execution_order'):
        if before[key] != after[key]:
            return False
    # Allow clarification of only the failed task's instructions, never its scope.
    def normalized(snap):
        source = snap['assignment']['source']
        tasks = [dict(t) for t in source['tasks']]
        tasks[2-lane].pop('question',None)
        return dict(source,tasks=tasks)
    return normalized(before)==normalized(after)


def inspect(folder, old, frame, new):
    from execution_check import check
    from flow import bound
    record = old.get('assignment')
    if (not record or 'carry' in record or not new.get('assignment')
            or len(old['roles'])!=2 or len(new['roles'])!=2 or old['plan'].get('workbench')):
        return None
    lane = select_lane(frame['rows'],schedule(record,2))
    if not lane or not same_contract(old,new,lane):
        return None
    require(not any(os.path.lexists(folder/name) for name in
                    ('result.json','testing.json','integrated.json','finished.json','STOP')),
            'previous run already advanced or stopped')
    require(not outstanding(folder) and eligible(old,new,frame),'previous run not held')
    head = digest(old)
    require(load(folder/'reserved.json')==head,'previous reservation mismatch')
    _, originals = bound(folder,head)
    candidate = check(folder,old,originals,dict(files={}),frame['calls'],True,only=lane)
    paths = ['odyssey-0','confirm-0',f'work-{lane}',f'review-{lane}']
    receipts = [load(folder/(name+'.json')) for name in paths]
    binding = dict(lane=lane,revision=frame['revision'],candidate=digest(candidate),
                   evidence=digest([head,frame,receipts]))
    return binding,candidate


def carried(folder,snap):
    proof = snap.get('assignment',{}).get('carry')
    if proof is None:
        return {}
    root, rev = identity(folder,snap)
    require(rev>1 and not os.path.lexists(root/'STOP'),'invalid retry')
    prior = root if rev==2 else root/f'revision-{rev-1}'
    old = load(prior/'plan.json')
    require(digest(old)==snap['previous_head'],'previous plan changed')
    result = inspect(prior,old,load(prior/'frame.json'),snap)
    require(result and digest(result[0])==digest(proof),'previous review changed')
    return {proof['lane']:result[1]}
