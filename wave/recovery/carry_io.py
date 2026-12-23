"""Carry peer-approved lanes into a fresh retry; ccc_retry_plan owns the policy."""
import os

from child_watch import outstanding
from dependencies import schedule
from plan import digest, load, require
from recovery import identity
from request_history import eligible

try:
    from native_metrics import call
except Exception:  # Missing Rust support rejects carry.
    call = None

_PAIR = 659
_PAIR_REUSE_TAG = 661
_BROKEN = -2
_PAIR_LANES = {1 | 2 << 8: 1, 2 | 1 << 8: 2}
_ROW_TYPES = (str, int, int, str, str, str)
_ALLOWED_GROUPS = ([[1, 2]], [[1], [2]], [[2], [1]])


def _pack(states, count):
    """Return four words of two 16-bit lane histories, or None if unsupported."""
    from approved_attempt import encode
    if not 2 <= count <= 8:
        return None
    words = [0, 0, 0, 0]
    for lane in range(1, count + 1):
        codes = encode(states[lane], retry=True)
        if codes is None or len(codes) > 4:
            return None
        for position, code in enumerate(codes):
            if type(code) is not int or not 0 <= code < 16:
                return None
            words[(lane - 1) // 2] |= code << (16 * ((lane - 1) % 2) + 4 * position)
    return words


def _native_plan(*args):
    """Return an exact int answer, None if unavailable, or _BROKEN."""
    if call is None:
        return None
    try:
        result = call('ccc_retry_plan', *args)
    except Exception:  # A binding failure always rejects carry.
        return _BROKEN
    return result if result is None or type(result) is int else _BROKEN


def _histories(rows, count):
    """Validate every row before filtering stages and collecting histories."""
    if type(rows) is not list:
        return None
    states = {lane: [] for lane in range(1, count + 1)}
    for row in rows:
        if type(row) is not list or len(row) != 6 or not all(
                type(value) is kind for value, kind in zip(row, _ROW_TYPES)):
            return None
        stage, lane, turn, status = row[:4]
        if stage in ('checks', 'final'):
            return None
        if stage in ('work', 'review'):
            if not 1 <= lane <= count or turn not in (0, 1):
                return None
            states[lane].append([stage, turn, status])
    # Terminal denial code 3 cannot create an approved history.
    for history in states.values():
        if (history and history[-1][0] == 'review'
                and history[-1][2] in ('anchor', 'failed', 'revise')):
            history[-1] = ['review', 0, 'revise']
    return states


def _pair_plan(rows, groups, present=(0, 0), tag=_PAIR):
    """Serialize a strict pair and ask Rust for the requested verdict.

    For reuse, peer pending means event 7, never missing history.
    """
    if (type(groups) is not list or any(
            type(level) is not list or any(type(item) is not int for item in level)
            for level in groups) or groups not in _ALLOWED_GROUPS):
        return 0
    states = _histories(rows, 2)
    words = _pack(states, 2) if states is not None else None
    if words is None or any(words[1:]):
        return 0
    first = sum(1 << (lane - 1) for lane in groups[0])
    return _native_plan(2, first, present[0], words[0], present[1], 0, tag)


def _pair_lane(rows, groups):
    """Return the reusable lane selected by Rust, or zero."""
    return _PAIR_LANES.get(_pair_plan(rows, groups), 0)


def _first_present(folder, lane):
    bit = 1
    for stage in ('work', 'review'):
        for suffix in ('', '-repair'):
            if os.path.lexists(folder/f'{stage}-{lane}{suffix}.json'):
                return bit
            bit <<= 1
    return 0


def approved_before_dispatch(folder, old, frame, groups):
    pulse = frame.get('pulse', {})
    calls = frame['calls']
    if (frame['revision'] != 1 or pulse.get('interruption') != 1
            or not old.get('execution_order') or pulse.get('call_counts') != [calls]*3):
        return None
    marker = folder/'interrupted.json'
    if not marker.is_file() or marker.is_symlink():
        return None
    interrupted = load(marker)
    if interrupted.get('head') != digest(old) or interrupted.get('phase') != 'go':
        return None
    verdict = _pair_plan(frame['rows'], groups,
                         (_first_present(folder, 1), _first_present(folder, 2)),
                         _PAIR_REUSE_TAG)
    return verdict if type(verdict) is int and verdict in (1, 2) else None


def _group_plan(deps, states, count):
    """Return the native 3..8 lane selection, rejecting unusable answers."""
    words = _pack(states, count) if states is not None else None
    if words is None:
        return (), set()
    masks = [0, 0]
    for lane, preds in deps.items():
        group, byte = divmod(lane - 1, 4)
        for pred in preds:
            masks[group] |= 1 << (8 * byte + pred - 1)
    result = _native_plan(count, *masks, *words)
    if type(result) is not int or not 0 <= result < 1 << 16:
        return (), set()
    reusable, failed = result & 0xff, result >> 8
    if ((reusable | failed) >> count or reusable & failed
            or (reusable and not failed)):
        return (), set()
    lanes = range(1, count + 1)
    return (tuple(lane for lane in lanes if reusable >> (lane - 1) & 1),
            {lane for lane in lanes if failed >> (lane - 1) & 1})


def selection(record, rows, count):
    """Return (reusable lane tuple, failed lane set) for a held run."""
    if type(count) is not int or not 2 <= count <= 8:
        return (), set()
    groups = schedule(record, count)
    if count == 2:
        lane = _pair_lane(rows, groups)
        return ((lane,), {3-lane}) if lane else ((), set())
    from handoff import predecessors
    deps = predecessors(record['draft']['table']['nodes'])
    if set(deps) != set(range(1, count + 1)):
        return (), set()
    return _group_plan(deps, _histories(rows, count), count)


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
