"""Carry peer-approved lanes into a fresh retry; ccc_retry_plan owns the policy."""
import os

from child_watch import outstanding
from dependencies import schedule
from plan import digest, load, require
from recovery import identity
from request_history import eligible
from reuse_rule import select_lane

try:
    from native_metrics import call
except Exception:  # optional accelerator; the fallback policy stays available
    call = None

_PAIR = 659  # ccc_retry_plan marker for the two-lane form
_BROKEN = -2  # the binding raised or returned something other than an exact int
_ROW = (str, int, int, str, str, str)
# Each reusable lane of a pair implies that the other lane failed.
_PAIR_LANES = {1 | 2 << 8: 1, 2 | 1 << 8: 2}


def _pack(states, count):
    """Return four words of two 16-bit lane histories, or None if unsupported."""
    from approved_attempt import encode
    if not 2 <= count <= 8:
        return None
    words = [0, 0, 0, 0]
    for lane in range(1, count + 1):
        codes = encode(states[lane], retry=True)
        if codes is None:
            return None
        for position, code in enumerate(codes):
            words[(lane - 1) // 2] |= code << (16 * ((lane - 1) % 2) + 4 * position)
    return words


def _native_plan(*args):
    """Return an exact int answer, None if unavailable, or _BROKEN."""
    if call is None:
        return None
    try:
        result = call('ccc_retry_plan', *args)
    except Exception:  # callers reject the carry; this never becomes a fallback
        return _BROKEN
    return result if result is None or type(result) is int else _BROKEN


def _pair_lane(rows, groups):
    """Return the native reusable lane, 0 for no carry, or None to use select_lane."""
    if type(rows) is not list:
        return None
    states = {1: [], 2: []}
    for row in rows:
        if (type(row) is not list or len(row) != len(_ROW)
                or any(type(value) is not kind for value, kind in zip(row, _ROW))):
            return None
        stage, lane, turn, status = row[:4]
        if stage in ('checks', 'final'):
            return 0  # an advanced run is never reusable, whatever follows
        if stage not in ('work', 'review'):
            continue  # untracked stages carry no lane or turn meaning
        if turn not in (0, 1) or lane not in states:
            return None
        states[lane].append([stage, turn, status])
    first = set(groups[0]) if groups else set()
    if not first or not first <= {1, 2}:
        return None
    words = _pack(states, 2)
    if words is None:
        return None
    mask = sum(1 << (lane - 1) for lane in first)
    result = _native_plan(2, mask, 0, words[0], 0, 0, _PAIR)
    if result is None or result == -1:  # -1 is also an older library's answer
        return None
    return _PAIR_LANES.get(result, 0)


def _failed_history(steps):
    """Whether nonempty steps ended in failure without any verified review."""
    return (steps[0][0] == 'work' and steps[-1][-1] in ('revise', 'anchor', 'failed')
            and not any(stage == 'review' and status == 'verified'
                        for stage, _, status in steps))


def _fallback(deps, states):
    """Select lanes without the native plan; schedule already validated the DAG."""
    from approved_attempt import approved_turn
    approved, failed = set(), set()
    for lane, steps in states.items():
        if steps == [['work', 0, 'pending']]:
            continue
        if approved_turn(steps) is not None:
            approved.add(lane)
        elif steps and _failed_history(steps):
            failed.add(lane)
        else:
            return (), set()
    # Reuse is all or nothing: every selected predecessor must be approved.
    if not failed or any(not approved.issuperset(deps[lane])
                         for lane in approved | failed):
        return (), failed
    return tuple(sorted(approved)), failed


def _group_plan(deps, states, count):
    """Return the native 3..8 lane selection, or None to use the fallback."""
    words = _pack(states, count)
    if words is None:
        return None
    masks = [0, 0]
    for lane, preds in deps.items():
        group, byte = divmod(lane - 1, 4)
        for pred in preds:
            masks[group] |= 1 << (8 * byte + pred - 1)
    result = _native_plan(count, *masks, *words)
    if result is None:
        return None
    # Any answer is final, so -1 and inconsistent values reject the carry.
    reusable, failed = result & 0xff, result >> 8
    if (not 0 <= result < 1 << 16 or (reusable | failed) >> count
            or reusable & failed or (reusable and not failed)):
        return (), set()
    lanes = range(1, count + 1)
    return (tuple(lane for lane in lanes if reusable >> (lane - 1) & 1),
            {lane for lane in lanes if failed >> (lane - 1) & 1})


def selection(record, rows, count):
    """Return (reusable lane tuple, failed lane set) for a held run."""
    groups = schedule(record,count)
    if count==2:
        lane = _pair_lane(rows,groups)
        if lane is None:
            lane = select_lane(rows,groups)
        return ((lane,), {3-lane}) if lane else ((), set())
    from handoff import predecessors
    deps = predecessors(record['draft']['table']['nodes'])
    if not 3 <= count <= 8 or set(deps) != set(range(1,count+1)):
        return (), set()
    states = {n:[] for n in deps}
    plain_lanes = True
    for stage,lane,turn,status,*_ in rows:
        if stage in ('checks','final'):
            return (), set()
        if stage not in ('work','review'):
            continue
        plain_lanes = plain_lanes and type(lane) is int
        if lane not in deps:
            return (), set()
        states[lane].append([stage,turn,status])
    planned = _group_plan(deps,states,count) if plain_lanes else None
    return planned if planned is not None else _fallback(deps,states)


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
