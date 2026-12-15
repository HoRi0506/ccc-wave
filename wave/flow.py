"""Read-only proposals and evidence collection. Optional isolated Python workbench."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from plan import digest, encode, prepare, save, load, require
from research import merge
from candidate import propose
from review_inputs import review_jobs
from peers import Peers, images
from session_scope import binding
from public_labels import for_plan
from runner_state import owner

QUESTION = """Answer the exact question from supplied excerpts only. Return
{"question":"copy the question exactly","claims":[{"key":"entity.metric","value":"string",
"url":"copy","published":null,"checked":"YYYY-MM-DD","locator":"copy","conditions":{}}],
"limitations":["any gaps"]}. Copy url, published, checked and locator verbatim from one source per claim.
Use common keys for identical metrics. Benchmark numbers require all six conditions as strings:
dataset,metric,input,hardware,precision,batch. Mark important claims critical:true and ambiguous ones uncertain:true. Omit unsupported claims. Never invent evidence."""
PROPOSE = """Return {"files":{"relative path":"entire updated UTF-8 content"}}.
Escape embedded newlines, backslashes and double quotes in every JSON string.
Only changed files, at least one. Omit unchanged files or return them verbatim. Keep interfaces stable. Every output key MUST be an exact path from task.files. Never create extra files, even tests."""


def budget(plan, roles):
    return 2 + len(roles)*(6 if plan.get('workbench') else 5 if plan.get('repair') else 3)


def brief(plan, roles, head):
    nested = any('context' in t or any('/' in p for p in t.get('files',[])+t.get('tests',[]))
                 for t in plan['tasks'])
    scope = 'Python package modules (context and tests read-only)' if nested else 'flat Python modules'
    return dict(max_calls=budget(plan, roles), plan={k:v for k,v in plan.items() if k!='root'}, roles=roles,
                plan_digest=head, verification=(
                    'Each task has [worker, optional reviewer]. Cite only the supplied source records. '
                    'Main compares claims against excerpts, flags conflicts and limitations. '
                    'Light skips peer verification, selective rechecks uncertain or disputed claims, '
                    'full reviews all claims per lane immediately. Main checks cross-lane conflicts after merge.' if plan['mode']=='research'
                    else (f'Worker chooses declared reads. Host tests only declared {scope} in '
                          'a sandbox before peer review. One correction shared by tests and review. '
                          'Merged isolated retest and opposite final review. No apply.' if plan.get('workbench')
                          else 'Each task has [worker, reviewer]. Review the candidate before any test. '
                    'If repair=true, each rejected code lane may receive one correction and re-review. '
                    'Trusted integration uses a copy and a second opposite-provider review. No apply.')))


def ready(plan, folder, *, revised=False, assignment=None):
    source = plan
    labels = for_plan(plan)
    plan = {k:v for k,v in plan.items() if k != "titles"}
    scope = binding(plan, folder)
    if assignment:
        from assigned_run import resolve
        record,plan,roles,originals = resolve(source,*assignment)
    else:
        roles, originals = prepare(plan)
    pins = images()
    snapshot = dict(execution_order=True, titles=labels, scope=scope, plan=plan, roles=roles, originals=digest(originals), images=pins)
    if assignment:
        snapshot['assignment'] = record
    if revised:
        from recovery import reserve
        folder = reserve(folder, snapshot)
    head = digest(snapshot)
    save(folder/'plan.json', snapshot)
    with owner(folder, snapshot, 'ready'):
        peers = Peers(folder, pins, budget(plan, roles))
        try:
            peers.approve('odyssey', brief(plan, roles, head))
        except BaseException:
            peers.event('result','anchor')
            raise
        save(folder/'approved.json', head)
    approval = dict(state='ready', head=head, roles=roles)
    if revised:
        approval['run'] = str(folder)
    from reuse import report
    approval.update(report(snapshot.get('assignment')))
    return approval


def research_review(peers, plan, roles, raw):
    report = merge(plan['level'], raw)
    # Full reviews have already run in the worker lanes. Selective review
    # needs the merged report to identify cross-source conflicts.
    jobs = review_jobs(report,plan['sources'],roles) if plan['level']=='selective' else []
    if jobs:
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futures = [pool.submit(peers.approve,'review',payload,lane,reviewer)
                       for lane,reviewer,payload in jobs]
            for completed in as_completed(futures):
                completed.result()
    return dict(state='evidence_collected', report=report)


def collect(peers, plan, roles, originals, record=None):
    research = plan['mode'] == 'research'

    def worker(lane, task):
        role, reviewer = roles[lane-1]
        if research:
            reply = peers.call('work', lane, role, QUESTION,
                               dict(question=task['question'],sources=plan['sources']))
            require(reply.get('question') == task['question'], 'different question')
            single = merge(plan['level'], [reply])
            for claim in reply['claims']:
                require(any(all(claim[k] == s[k] for k in ('url','locator','checked','published'))
                            for s in plan['sources']), 'unknown citation')
        else:
            sources = {p:originals[p] for p in task['files']+task.get('tests',[])+task.get('context',[])}
            return propose(peers,lane,roles[lane-1],task,sources,PROPOSE,plan.get('repair',False))
        peers.event('work', 'verified', lane, role)
        if plan['level']=='full':
            _, reviewer, payload = review_jobs(single,plan['sources'],[roles[lane-1]])[0]
            peers.approve('review',payload,lane,reviewer)
        return reply

    from dependencies import dispatch
    results = dispatch(peers, plan['tasks'], worker, record)
    if research:
        return research_review(peers, plan, roles, results)
    files = {k:v for r in results for k,v in r['files'].items()}
    require(len(encode(files)) <= 160000, 'combined candidates too large; split tasks into smaller plans')
    return dict(state='reviewed_candidates', files=files)


def bound(folder, head):
    snap = load(folder/'plan.json')
    require(digest(snap) == head == load(folder/'approved.json'), 'head mismatch')
    require(snap.get('scope') == binding(snap['plan'],folder), 'session or selection changed; replan')
    if 'assignment' in snap:
        from assigned_run import recheck, approved
        roles, originals = recheck(snap)
        approved(folder,snap,head)
    else:
        roles, originals = prepare(snap['plan'])
    require(digest(originals) == snap['originals'] and roles == snap['roles'], 'source or role drift')
    from reuse import carried
    carried(folder,snap)
    return snap, originals


def go(folder, head):
    snap, originals = bound(folder, head)
    with owner(folder, snap, 'go'):
        save(folder/'reserved.json', head)
        peers = Peers(folder, snap['images'], budget(snap['plan'], snap['roles']), True)
        plan, roles = snap['plan'], snap['roles']
        try:
            peers.approve('confirm', brief(plan, roles, head))
            bound(folder, head)
            from reuse import carried, report
            peers.carried = carried(folder,snap)
            result = collect(peers, plan, roles, originals, snap.get('assignment'))
            bound(folder, head)
            require(not (folder/'STOP').exists(), 'stopped')
            require(len(encode(result)) <= 524288, 'result too large; reduce claims or split tasks')
            save(folder/'result.json', result)
            peers.event('result', 'running')
            return dict(state=result['state'], path=str(folder/'result.json'),
                        result_hash=digest(result), calls=peers.calls,
                        **report(snap.get('assignment')))
        except BaseException:
            peers.event('result','anchor')
            raise


def finish(folder, head, result_hash, status):
    # Clear is the final display label. Keep the verified wire receipt compatible.
    if status == 'clear':
        status = 'verified'
    from completion import locked, current
    from finish_receipt import record
    from runner_lock import exclusive
    with exclusive(folder), locked(folder):
        snap, originals = bound(folder, head)
        current(folder, snap)
        from runner_state import marker
        require(not marker(folder) and not (folder/'interrupted.json').exists(),
                'runner active or interrupted')
        result = load(folder/'result.json')
        require(digest(result) == result_hash and status in ('verified','anchor'), 'invalid result')
        if status == 'verified' and result['state'] == 'reviewed_candidates':
            require(load(folder/'integrated.json') == result_hash, 'integration missing')
        require(status == 'anchor' or not (folder/'STOP').exists(), 'stopped')
        from pending_delivery import note
        receipt = dict(head=head, result=result_hash, status=status)
        peers = Peers(folder, snap['images'], budget(snap['plan'], snap['roles']), True)
        if status == 'verified' and snap['plan']['mode']=='code':
            try:
                peers.verify(snap, originals, result)
            except ValueError:
                if not (folder/'finished.json').exists():
                    peers.event('result','anchor')
                raise
        fresh = record(folder, receipt)
        note(folder, receipt, 'pending')
        delivery = peers.complete(status)
        note(folder, receipt, delivery)
        return dict(state=status, delivery=delivery, replayed=not fresh)


def integrate(folder, head, result_hash):
    import checks
    snap, originals = bound(folder, head)
    plan, roles = snap['plan'], snap['roles']
    result = load(folder/'result.json')
    require(digest(result) == result_hash and result['state'] == 'reviewed_candidates'
            and plan['mode']=='code' and not (folder/'finished.json').exists()
            and not (folder/'STOP').exists(), 'integration scope')
    with owner(folder, snap, 'integration'):
        save(folder/'testing.json', result_hash)
        peers = Peers(folder, snap['images'], budget(plan, roles), True)
        try:
            peers.verify(snap, originals, result, True)
            peers.event('checks','running')
            if plan.get('workbench'):
                import bench, bench_tests
                report = bench_tests.integrate(plan,originals,result['files'],lambda: bench.stopped(peers))
            else:
                report = checks.run(plan['root'], list(originals), result['files'])
            save(folder/'checks.json', report)
            require(report['state'] == 'verified', 'checks incomplete, inspect checks.json')
            from pulse import test_total
            total = test_total(report)
            if 0 < total <= 4294967295:
                peers.live.data['pulse']['tests_passed'] = total
            peers.event('checks','verified')
            for lane, (_, reviewer) in enumerate(roles, 1):
                peers.approve('final', dict(tasks=plan['tasks'], originals=originals,
                              files=result['files'], checks='passed'), lane, reviewer)
            bound(folder, head)
            peers.verify(snap, originals, result)
            save(folder/'integrated.json', result_hash)
            peers.event('result','running')
            return dict(state='verified_integration', applied=False, calls=peers.calls)
        except BaseException:
            peers.event('result','anchor')
            raise
