"""Carry peer-approved lanes into a fresh, independently approved retry."""
import os

from child_watch import outstanding
from dependencies import schedule
from plan import digest, load, require
from recovery import identity
from request_history import eligible
from reuse_rule import select_lane


def selection(record, rows, count):
    groups = schedule(record,count)
    if count==2:
        lane = select_lane(rows,groups)
        return ((lane,), {3-lane}) if lane else ((), set())
    from handoff import predecessors
    from multi_reuse import reusable
    from approved_attempt import approved_turn
    deps = predecessors(record['draft']['table']['nodes'])
    states = {n:[] for n in deps}
    plain_lanes = type(deps) is dict
    for stage,lane,turn,status,*_ in rows:
        if stage in ('checks','final'):
            return (), set()
        if stage not in ('work','review'):
            continue
        if type(lane) is not int:
            plain_lanes = False
        if lane not in deps:
            return (), set()
        states[lane].append([stage,turn,status])
    if plain_lanes:
        from retry_lanes import classify
        result = classify(states,count)
        if result is not None:
            approved,failed = result
            return reusable(deps,approved,failed), failed
    approved,failed = set(),set()
    for lane,steps in states.items():
        if steps == [['work',0,'pending']]:
            continue
        if approved_turn(steps) is not None:
            approved.add(lane)
        elif (steps and steps[0][0]=='work' and steps[-1][-1] in ('revise','anchor','failed')
              and not any(s=='review' and state=='verified' for s,_,state in steps)):
            failed.add(lane)
        else:
            return (), set()
    return reusable(deps,approved,failed), failed


def same_contract(before, after, failed):
    for key in ('scope','roles','originals','images','execution_order'):
        if before[key] != after[key]:
            return False
    # Allow clarification of only the failed task's instructions, never its scope.
    def normalized(snap):
        source = snap['assignment']['source']
        tasks = [dict(t) for t in source['tasks']]
        for lane in failed:
            tasks[lane-1].pop('question',None)
        return dict(source,tasks=tasks)
    return normalized(before)==normalized(after)


def inspect(folder, old, frame, new):
    from execution_check import check
    from flow import bound
    record = old.get('assignment')
    if (not record or not new.get('assignment')
            or len(old['roles'])<2 or len(old['roles'])!=len(new['roles']) or old['plan'].get('workbench')):
        return None
    repeated = 'carry' in record
    if repeated:
        _, revision = identity(folder,old)
        if not 2 <= revision <= 3:
            return None
    count = len(old['roles'])
    lanes,failed = selection(record,frame['rows'],count)
    resumed_pending = False
    if (not lanes and not repeated and count == 2
            and frame.get('pulse',{}).get('interruption') == 1):
        from pending_carry import approved_before_dispatch
        lane = approved_before_dispatch(folder, old, frame, schedule(record,count))
        if lane:
            lanes, failed, resumed_pending = (lane,), set(), True
    if not lanes or not same_contract(old,new,failed):
        return None
    if repeated:
        proof = record['carry']
        previous_lanes = proof['lanes'] if 'lanes' in proof else [proof['lane']]
        if (not set(previous_lanes).issubset(lanes)
                or (count == 2 and set(lanes) != set(previous_lanes))):
            return None
    require(not any(os.path.lexists(folder/name) for name in
                    ('result.json','testing.json','integrated.json','finished.json','STOP')),
            'previous run already advanced or stopped')
    require(not outstanding(folder) and eligible(old,new,frame),'previous run not held')
    head = digest(old)
    require(load(folder/'reserved.json')==head,'previous reservation mismatch')
    _, originals = bound(folder,head)
    if count>2:
        candidates,receipts,repaired = check(folder,old,originals,dict(files={}),
                                             frame['calls'],True,only=lanes)
        binding = dict(lanes=list(lanes),repaired_lanes=repaired,revision=frame['revision'],
                       candidate=digest(candidates),evidence=digest([head,frame,receipts]))
        return binding,candidates
    lane = lanes[0]
    candidate,receipts,turn = check(folder,old,originals,dict(files={}),frame['calls'],True,only=lane)
    if resumed_pending:
        require(len(receipts) == frame['calls'], 'unaccounted calls before pending lane')
    binding = dict(lane=lane,revision=frame['revision'],candidate=digest(candidate),
                   evidence=digest([head,frame,receipts]))
    if turn:
        binding['repaired'] = True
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
    if 'lanes' in proof:
        return result[1]
    return {proof['lane']:result[1]}


def report(record):
    proof = (record or {}).get('carry')
    if not proof:
        return {}
    if 'lanes' in proof:
        return dict(reused_lanes=proof['lanes'])
    return dict(reused_lane=proof['lane'])
