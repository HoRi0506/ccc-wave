"""Check code-lane receipts against the bound plan, including any correction."""
from candidate import can_correct, validate, bad_format
from lane_audit import audit
from plan import digest, load, require, selection


PASS = dict(verdict='pass',findings=[])


def profile(role):
    return (role['provider'],role['model'],role['effort'])


def check(folder, snap, originals, result, calls, preflight=False):
    import bench, bench_tests
    from flow import brief
    plan = snap['plan']
    full = dict(tasks=plan['tasks'], originals=originals, files=result['files'], checks='passed')
    seen = set()
    used = set()
    last = {}
    ordinals = set()

    def receipt(stage, lane, turn, role, packet):
        suffix = '-repair' if turn else ''
        path = folder/f'{stage}-{lane}{suffix}.json'
        item = load(path)
        session = item['session']
        if snap.get('execution_order'):
            order = item['ordinal']
            require(type(order) is int and 1 <= order <= calls and order not in ordinals
                    and order > last.get(lane,2 if lane else 0), 'invalid order')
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
        return item['reply']

    for stage in ('odyssey','confirm'):
        reply = receipt(stage,0,0,selection('claude',True),brief(plan,snap['roles'],digest(snap)))
        require(reply==PASS,'missing approval')
    merged = {}
    for lane,(worker,reviewer) in enumerate(snap['roles'],1):
        task = plan['tasks'][lane-1]
        sources = {p:originals[p] for p in task['files']+task.get('tests',[])}
        packet = dict(task=task,sources=sources)
        if plan.get('workbench'):
            choice = receipt('explore',lane,0,worker,bench.catalog(task))
            packet = bench.packet(task,sources,choice)
        observed = []
        for turn in range(2):
            response = receipt('work',lane,turn,worker,packet)
            if bad_format(response):
                require(not turn and plan.get('repair'),'invalid correction')
                packet['format_retry'] = True
                continue
            candidate = validate(response,sources)
            require(candidate != packet.get('previous'),'unchanged')
            report = None
            if plan.get('workbench'):
                report = bench.replay(folder,used,lane,turn,packet,response,sources)
                if report['outcome'] != 'passed':
                    require(not turn and plan.get('repair'), 'worker tests failed')
                    packet.update(previous=candidate,test_report=report)
                    continue
            observed.append(('work',turn,*profile(worker),'verified'))
            review = receipt('review',lane,turn,reviewer,
                             bench.review(task,sources,candidate,report))
            if review==PASS:
                merged.update(candidate['files'])
                observed.append(('review',turn,*profile(reviewer),'verified'))
                break
            require(not turn and plan.get('repair') and can_correct(review),'invalid review')
            observed.append(('review',turn,*profile(reviewer),'revise'))
            packet.update(previous=candidate,findings=review['findings'])
        require(review==PASS, 'no passing review')
        if preflight:
            continue
        require(receipt('final',lane,0,reviewer,full)==PASS,'missing final')
        observed.append(('final',1 if turn else 0,*profile(reviewer),'verified'))
        # A malformed envelope never entered review. Only its replacement
        # counts as a candidate, but both calls above require separate receipts.
        if packet.get('format_retry') or 'test_report' in packet:
            observed = [(s,0,*rest) for s,_,*rest in observed]
        expected = [('work',0,*profile(worker),'verified'),
                    ('review',0,*profile(reviewer),'verified'),
                    ('final',0,*profile(reviewer),'verified')]
        if len(observed)==5:
            expected = [expected[0],('review',0,*profile(reviewer),'revise'),
                        ('work',1,*profile(worker),'verified'),
                        ('review',1,*profile(reviewer),'verified'),
                        ('final',1,*profile(reviewer),'verified')]
        require(audit(expected,observed),'invalid lane')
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
