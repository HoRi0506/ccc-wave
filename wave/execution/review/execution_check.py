"""Check code-lane receipts against the bound plan, including any correction."""
import native_metrics
from dependencies import schedule, with_inputs
from candidate import can_correct, validate, bad_format
from lane_audit import audit, matches_attempts
from plan import digest, load, require, selection


PASS = dict(verdict='pass',findings=[])
SHAPE_BITS = dict(session=1, role=2, request=4, reply=8, ordinal=16)
SHAPE_ERRORS = {
    1: 'saved review unreadable; automatic retry blocked',
    2: 'saved review is not an object; automatic retry blocked',
    3: 'saved review is missing required fields; automatic retry blocked',
}


def profile(role):
    return (role['provider'],role['model'],role['effort'])


def check(folder, snap, originals, result, calls, preflight=False, *, only=None, review_gap=None):
    import bench, bench_tests
    from approval_policy import review_input, stages
    approvals = stages(snap)
    plan = snap['plan']
    full = dict(tasks=plan['tasks'], originals=originals, files=result['files'], checks='passed')
    seen = set()
    used = set()
    evidence = []
    last = {}
    ordinals = set()
    accepted = {}
    passed_at = {}
    record = snap.get('assignment')
    groups = schedule(record, len(snap['roles']))
    from handoff import predecessors
    from review_order import after_reviews
    deps = predecessors(record['draft']['table']['nodes']) if record else {}
    from carry_io import carried
    reuse = carried(folder,snap)
    require(len(groups)==1 or snap.get('execution_order'), 'missing dependency order')

    subset = {only} if type(only) is int else only
    replayed = {}
    repaired = []
    carried_repairs = []
    if subset is not None and reuse:
        require(preflight and set(reuse) <= set(subset)
                and (len(snap['roles']) > 2 or set(subset) == set(reuse)),
                'unsupported prior attempt')
        proof = record['carry']
        carried_repairs = (proof.get('repaired_lanes', []) if 'lanes' in proof
                           else [proof['lane']] if proof.get('repaired') else [])

    if review_gap is not None:
        require(review_gap in ('unsent','saved') and preflight and only is None
                and 'extension' in snap and record and len(snap['roles']) == 1
                and not plan.get('workbench') and not reuse, 'not an addition checkpoint')

    def receipt(stage, lane, turn, role, packet):
        suffix = '-repair' if turn else ''
        path = folder/f'{stage}-{lane}{suffix}.json'
        if 'assignment' in snap:
            from assigned_run import packet as assigned_packet
            packet = assigned_packet(snap['assignment'],stage,lane,role,packet)
        if stage=='review' and review_gap=='saved':
            item = load_saved_review(path, int(bool(snap.get('execution_order'))))
        else:
            item = load(path)
        session = item['session']
        if snap.get('execution_order'):
            order = item['ordinal']
            require(type(order) is int and 1 <= order <= calls and order not in ordinals
                    and order > last.get(lane,len(approvals) if lane else 0), 'invalid order')
            if stage=='work' and record:
                required = tuple(p for p in deps[lane] if p not in reuse)
                require(after_reviews(required, passed_at, order), 'work before predecessor review')
            if lane == 0:
                require(order==(1 if stage=='odyssey' else 2),'approval order')
            if stage=='final':
                require(order==calls-len(snap['roles'])+lane,'final order')
            last[lane] = order
            ordinals.add(order)
        require(item['role']==role and item['request']==digest(packet)
                and session not in seen and isinstance(session,str) and len(session)==64
                and all(c in '0123456789abcdef' for c in session)
                and load(folder/'sessions'/session)==dict(stage=stage,lane=lane),
                'execution mismatch')
        seen.add(session)
        used.add(path)
        if only is not None:
            evidence.append(item)
        return item['reply']

    for stage in approvals:
        approver = selection('claude',True)
        if stage=='odyssey' and snap.get('assignment'):
            from assigned_run import odyssey_role
            approver = odyssey_role(snap['assignment'])
        reply = receipt(stage,0,0,approver,review_input(snap, digest(snap)))
        require(reply==PASS,'missing approval')
    merged = {}
    if plan.get('workbench') or 'assignment' in snap:
        rows = load(folder/'frame.json')['rows']
        require(all(type(row[1]) is int and 1 <= row[1] <= len(snap['roles'])
                    for row in rows if row[0] in ('work','review')), 'invalid attempt lane')
    for lane in (i for group in groups for i in group):
        if subset is not None and lane not in subset:
            continue
        worker,reviewer = snap['roles'][lane-1]
        if lane in reuse:
            accepted[lane] = reuse[lane]
            merged.update(reuse[lane]['files'])
            observed = [('work',0,*profile(worker),'verified'),
                        ('review',0,*profile(reviewer),'verified')]
            require(matches_attempts(rows,lane,observed),'reuse display mismatch')
            if only is not None:
                require(not any(path for stage in ('work','review')
                                for path in folder.glob(f'{stage}-{lane}*.json')),
                        'unexpected prior receipt')
                if type(only) is int:
                    return reuse[lane], evidence, int(lane in carried_repairs)
                replayed[lane] = reuse[lane]
                if lane in carried_repairs:
                    repaired.append(lane)
                continue
            if not preflight:
                require(receipt('final',lane,0,reviewer,full)==PASS,'missing fresh final')
            continue
        task = with_inputs(record, lane, plan['tasks'][lane-1], accepted)
        sources = {p:originals[p] for p in task['files']+task.get('tests',[])+task.get('context',[])}
        packet = dict(task=task,sources=sources)
        if plan.get('workbench'):
            choice = receipt('explore',lane,0,worker,bench.catalog(task))
            packet = bench.packet(task,sources,choice)
        observed = []
        for turn in range(2):
            response = receipt('work',lane,turn,worker,packet)
            if bad_format(response):
                require(not turn and plan.get('repair'),'invalid correction')
                observed.append(('work',turn,*profile(worker),'failed'))
                packet['format_retry'] = True
                continue
            candidate = validate(response,{p:sources[p] for p in task['files'] if p in sources})
            require(candidate != packet.get('previous'),'unchanged')
            report = None
            if plan.get('workbench'):
                report = bench.replay(folder,used,lane,turn,packet,response,sources)
                if report['outcome'] != 'passed':
                    require(not turn and plan.get('repair'), 'worker tests failed')
                    observed.append(('work',turn,*profile(worker),'failed'))
                    packet.update(previous=candidate,test_report=report)
                    continue
            observed.append(('work',turn,*profile(worker),'verified'))
            if review_gap == 'unsent':
                require(not turn and matches_attempts(rows,lane,observed), 'unexpected review')
                merged.update(candidate['files'])
                break
            review = receipt('review',lane,turn,reviewer,
                             bench.review(task,sources,candidate,report))
            if review==PASS:
                accepted[lane] = candidate
                passed_at[lane] = last.get(lane,0)
                merged.update(candidate['files'])
                observed.append(('review',turn,*profile(reviewer),'verified'))
                break
            require(not turn and plan.get('repair') and can_correct(review),'invalid review')
            observed.append(('review',turn,*profile(reviewer),'revise'))
            packet.update(previous=candidate,findings=review['findings'])
        if review_gap == 'unsent':
            require(merged, 'missing work')
            continue
        require(review==PASS, 'no passing review')
        if review_gap == 'saved':
            require(not turn, 'unsupported review turn')
            observed[-1] = ('review',0,*profile(reviewer),'anchor')
        if plan.get('workbench') or 'assignment' in snap:
            require(matches_attempts(rows,lane,observed), 'attempt history mismatch')
        if only is not None:
            from approved_attempt import approved_turn
            steps = [[stage,n,status] for stage,n,*_,status in observed]
            require(preflight and approved_turn(steps)==turn,
                    'unsupported prior attempt')
            require(all(path in used for stage in ('work','review')
                        for path in folder.glob(f'{stage}-{lane}*.json')),
                    'unexpected prior receipt')
            if type(only) is int:
                return candidate, evidence, turn
            replayed[lane] = candidate
            if turn:
                repaired.append(lane)
            continue
        if preflight:
            continue
        require(receipt('final',lane,0,reviewer,full)==PASS,'missing final')
        observed.append(('final',1 if turn else 0,*profile(reviewer),'verified'))
        expected = [('work',turn,*profile(worker),'verified'),
                    ('review',turn,*profile(reviewer),'verified'),
                    ('final',turn,*profile(reviewer),'verified')]
        if packet.get('format_retry') or 'test_report' in packet:
            expected.insert(0, ('work',0,*profile(worker),'failed'))
        elif 'findings' in packet:
            expected[:0] = [('work',0,*profile(worker),'verified'),
                            ('review',0,*profile(reviewer),'revise')]
        require(audit(expected,observed,assigned='assignment' in snap),'invalid lane')
    if subset is not None:
        require(replayed and set(replayed)==set(subset), 'incomplete replay')
        return replayed, evidence, sorted(repaired)
    require(merged==result['files'] and len(seen)==calls
            and set(p.name for p in (folder/'sessions').iterdir())==seen
            and all(p in used for stage in ('bench','explore','work','review','final','confirm','odyssey')
                    for p in folder.glob(stage+'-*.json')), 'unexpected execution')
    if not preflight:
        if plan.get('workbench'):
            tests = [p for t in plan['tasks'] for p in t['tests']]
            expected = bench_tests.report({**originals,**merged},tests,'passed')
            require(load(folder/'checks.json')['bench']==expected, 'integration test mismatch')
        require(load(folder/'checks.json')['state']=='verified','missing checks')


def load_saved_review(path, ordered):
    """Load a saved review once; reject incomplete structure with a fixed reason.

    Success only means the required keys exist; the caller still checks every value.
    """
    item, kind, fields = None, 0, 0
    try:
        item = load(path)
        kind = 2 if isinstance(item, dict) else 1
    except (OSError, ValueError, RecursionError):
        pass  # Kind 0 is always rejected below, without quoting receipt contents.
    if kind == 2:
        fields = sum(bit for name, bit in SHAPE_BITS.items() if name in item)
    required = 31 if ordered else 15
    if kind == 2:
        expected = 0 if fields & required == required else 3
    else:
        expected = kind + 1
    try:
        shape = native_metrics.call('ccc_receipt_shape', kind, fields, ordered)
    except Exception:
        shape = None  # The independent Python classification remains authoritative.
    if type(shape) is not int or shape != expected:
        shape = expected
    if shape:
        raise ValueError(SHAPE_ERRORS[shape])
    return item
