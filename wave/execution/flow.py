"""Read-only proposals and evidence collection. Optional isolated Python workbench."""
from pathlib import Path
from plan import digest, encode, prepare, save, load, require
from candidate import propose
from peers import Peers, images
from session_scope import binding
from public_labels import for_plan
from runner_state import owner
from approval_policy import review_input, stages

PROPOSE = """Return {"files":{"relative path":"entire updated UTF-8 content"}}.
Escape embedded newlines, backslashes and double quotes in every JSON string.
Only changed files, at least one. Omit unchanged files or return them verbatim. Keep interfaces stable. Every output key MUST be an exact path from task.files. Never create extra files, even tests."""


def budget(plan, roles):
    return 2 + len(roles)*(6 if plan.get('workbench') else 5 if plan.get('repair') else 3)


def brief(plan, roles, head):
    nested = any('context' in t or any('/' in p for p in t.get('files',[])+t.get('tests',[]))
                 for t in plan['tasks'])
    discovery = ''
    if plan['mode'] == 'research' and plan.get('sources') == []:
        from research_search import POLICY
        discovery = POLICY
    scope = 'Python package modules (context and tests read-only)' if nested else 'flat Python modules'
    return dict(max_calls=budget(plan, roles), plan={k:v for k,v in plan.items() if k!='root'}, roles=roles,
                plan_digest=head, verification=(
                    discovery + 'Each task has [worker, optional reviewer]. Cite only the supplied source records. '
                    'Main compares claims against excerpts, flags conflicts and limitations. '
                    'Light skips peer verification, selective rechecks uncertain or disputed claims, '
                    'full reviews all claims per lane immediately. Main checks cross-lane conflicts after merge.' if plan['mode']=='research'
                    else (f'Worker chooses declared reads. Host tests only declared {scope} in '
                          'a sandbox before peer review. One correction shared by tests and review. '
                          'Merged isolated retest and opposite final review. No apply.' if plan.get('workbench')
                          else 'Each task has [worker, reviewer]. Review the candidate before any test. '
                    'If repair=true, each rejected code lane may receive one correction and re-review. '
                    'Trusted integration uses a copy and a second opposite-provider review. No apply.')))


def ready(plan, folder, *, revised=False, assignment=None,
          extend=False, enqueue=False, resume_queue=False, watch_id=None, recovery_head=None,
          inherited=None):
    source = plan
    labels = for_plan(plan)
    plan = {k:v for k,v in plan.items() if k != "titles"}
    scope = binding(plan, folder)
    if assignment:
        from assigned_run import resolve
        record,plan,roles,originals = resolve(source,*assignment)
    else:
        roles, originals = prepare(plan)
    from check_readiness import require_mixed_tests
    require_mixed_tests(plan)
    if plan.get('workbench'):
        import bench_tests
        bench_tests.preflight()
    pins = images()
    snapshot = dict(execution_order=True, titles=labels, scope=scope, plan=plan, roles=roles, originals=digest(originals), images=pins)
    snapshot['review_once'] = True
    if assignment:
        snapshot['assignment'] = record
        from plan_feedback import routed
        if routed(record):
            snapshot['single_review'] = True
        if extend:
            from addition_queue import attach
            folder = attach(folder, snapshot, enqueue, resume_queue, watch_id, inherited)
            if watch_id:
                save(folder/'queue-watch.json', dict(watch=watch_id, head=digest(snapshot)))
    if revised:
        from recovery import reserve
        folder = reserve(folder, snapshot, recovery_head)
    head = digest(snapshot)
    save(folder/'plan.json', snapshot)
    with owner(folder, snapshot, 'ready'):
        peers = Peers(folder, pins, budget(plan, roles))
        try:
            peers.approve('odyssey', review_input(snapshot, head))
        except BaseException:
            peers.event('result','anchor')
            raise
        save(folder/'approved.json', head)
        if snapshot.get('queue_order'):
            from queue_handoff import show_queue
            show_queue(folder)
    approval = dict(state='ready', head=head, roles=roles)
    if assignment and routed(record):
        from plan_feedback import feedback
        approval['odyssey'] = feedback(folder, 'pass', [])
    if revised or extend:
        approval['run'] = str(folder)
    from reuse import report
    approval.update(report(snapshot.get('assignment')))
    return approval


def collect(peers, plan, roles, originals, record=None):
    if plan['mode'] == 'research':
        from research_search import collect_research
        return collect_research(peers, plan, roles)

    def worker(lane, task):
        sources = {p:originals[p] for p in task['files']+task.get('tests',[])+task.get('context',[])}
        return propose(peers,lane,roles[lane-1],task,sources,PROPOSE,plan.get('repair',False))

    from dependencies import dispatch
    results = dispatch(peers, plan['tasks'], worker, record)
    files = {k:v for r in results for k,v in r['files'].items()}
    require(len(encode(files)) <= 160000, 'combined candidates too large; split tasks into smaller plans')
    return dict(state='reviewed_candidates', files=files)


def bound(folder, head):
    snap = load(folder/'plan.json')
    require(digest(snap) == head == load(folder/'approved.json'), 'head mismatch')
    require(snap.get('scope') == binding(snap['plan'],folder), 'session or selection changed; replan')
    if 'extension' in snap:
        from extensions import check_parent
        check_parent(folder, snap)
    if 'assignment' in snap:
        from assigned_run import recheck, approved
        roles, originals = recheck(snap)
        approved(folder,snap,head)
    else:
        roles, originals = prepare(snap['plan'])
        if snap.get('review_once'):
            from assigned_run import approved
            approved(folder, snap, head)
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
            require(not (folder/'STOP').exists(), 'stopped')
            if 'confirm' in stages(snap):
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


def finish(folder, head, result_hash, status, *, expected_scope=None):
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
        if status == 'verified':
            from combined_checks import verify
            if expected_scope is not None:
                require(load(folder/'combined.json') == dict(scope=expected_scope), 'approval changed')
            verify(folder, head)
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
        from completion import deliver_receipt
        delivery = deliver_receipt(folder, receipt, peers)
        return dict(state=status, delivery=delivery, replayed=not fresh)


def validate_owners(tasks, roles, files):
    if (not isinstance(tasks, list) or not tasks
            or not isinstance(roles, list) or len(tasks) != len(roles)
            or not isinstance(files, dict)):
        raise ValueError('invalid ownership inputs')
    owned = set()
    assignments = []
    for task, pair in zip(tasks, roles):
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                or not all(isinstance(role, dict) for role in pair)):
            raise ValueError('invalid role pair')
        first, second = pair[0].get('provider'), pair[1].get('provider')
        if not ((first == 'codex' and second == 'claude')
                or (first == 'claude' and second == 'codex')):
            raise ValueError('invalid role providers')
        if not isinstance(task, dict):
            raise ValueError('invalid task')
        paths = task.get('files')
        if (not isinstance(paths, list) or not paths
                or not all(isinstance(path, str) for path in paths)):
            raise ValueError('invalid task files')
        assigned = set(paths)
        if len(assigned) != len(paths) or owned.intersection(assigned):
            raise ValueError('duplicate file ownership')
        owned.update(assigned)
        assignments.append(assigned)
    returned = set(files)
    if not returned.issubset(owned):
        raise ValueError('unowned result files')
    if any(not returned.intersection(assigned) for assigned in assignments):
        raise ValueError('missing task result files')


def integrate(folder, head, result_hash, *, expected_tree=None):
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
            validate_owners(plan['tasks'], roles, result['files'])
            peers.verify(snap, originals, result, True)
            import structure_audit
            report = structure_audit.evaluate(originals, result['files'])
            save(folder/'structure.json', report)
            require(not report['new_cycles'], 'new Python import cycle')
            peers.event('checks','running')
            if plan.get('workbench'):
                import bench, bench_tests
                report = bench_tests.integrate(plan,originals,result['files'],lambda: bench.stopped(peers))
            else:
                options = {} if expected_tree is None else dict(expected_tree=expected_tree)
                report = checks.run(plan['root'], list(originals), result['files'], **options)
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
