"""Read-only proposals and evidence collection. No execution of model outputs."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from plan import digest, encode, prepare, save, load, require
from research import merge
from peers import Peers, images
from session_scope import binding
from public_labels import for_plan

QUESTION = """Answer the exact question from supplied excerpts only. Return
{"question":"copy the question exactly","claims":[{"key":"entity.metric","value":"string",
"url":"copy","published":null,"checked":"YYYY-MM-DD","locator":"copy","conditions":{}}],
"limitations":["any gaps"]}. Copy url, published, checked and locator verbatim from one source per claim.
Use common keys for identical metrics. Benchmark numbers require all six conditions as strings:
dataset,metric,input,hardware,precision,batch. Mark important claims critical:true and ambiguous ones uncertain:true. Omit unsupported claims. Never invent evidence."""
PROPOSE = """Return {"files":{"relative path":"entire updated UTF-8 content"}}.
Only changed files, at least one. Omit unchanged files or return them verbatim. Keep interfaces stable. Include tests when requested within scope."""


def brief(plan, roles, head):
    return dict(plan={k:v for k,v in plan.items() if k!='root'}, roles=roles,
                plan_digest=head, verification=(
                    'Each task has [worker, optional reviewer]. Cite only the supplied source records. '
                    'Main compares claims against excerpts, flags conflicts and limitations. '
                    'Light skips peer verification, selective rechecks uncertain or disputed claims, '
                    'full requires opposite-provider review of all claims.' if plan['mode']=='research'
                    else 'Each task has [worker, reviewer]. Review the candidate before any test. '
                    'Trusted integration uses a copy and a second opposite-provider review. No apply.'))


def ready(plan, folder):
    labels = for_plan(plan)
    plan = {k:v for k,v in plan.items() if k != "titles"}
    scope = binding(plan, folder)
    roles, originals = prepare(plan)
    pins = images()
    snapshot = dict(titles=labels, scope=scope, plan=plan, roles=roles, originals=digest(originals), images=pins)
    head = digest(snapshot)
    save(folder/'plan.json', snapshot)
    peers = Peers(folder, pins, 2 + len(roles)*3)
    try:
        peers.approve('odyssey', brief(plan, roles, head))
    except BaseException:
        peers.event('result','anchor')
        raise
    save(folder/'approved.json', head)
    return dict(state='ready', head=head, roles=roles)


def research_review(peers, plan, roles, raw):
    report = merge(plan['level'], raw)
    for lane, (_, reviewer) in enumerate(roles, 1):
        selected = [c for c in report['claims'] if c['result'] == lane
                    and c['id'] in report['review_ids']]
        if selected:
            peers.approve('review', dict(selected=selected, evidence=plan['sources'],
                          question=report['questions'][lane-1], conflicts=report['conflicts'],
                          context=report['claims']), lane, reviewer)
    return dict(state='evidence_collected', report=report)


def collect(peers, plan, roles, originals):
    research = plan['mode'] == 'research'

    def worker(lane, task):
        role, reviewer = roles[lane-1]
        if research:
            reply = peers.call('work', lane, role, QUESTION,
                               dict(question=task['question'],sources=plan['sources']))
            require(reply.get('question') == task['question'], 'different question')
            merge(plan['level'], [reply])
            for claim in reply['claims']:
                require(any(all(claim[k] == s[k] for k in ('url','locator','checked','published'))
                            for s in plan['sources']), 'unknown citation')
        else:
            sources = {p:originals[p] for p in task['files']}
            reply = peers.call('work', lane, role, PROPOSE, dict(task=task,sources=sources))
            require(set(reply) == {'files'} and isinstance(reply['files'], dict)
                    and reply['files'].keys() <= sources.keys(), 'file scope')
            changed = {k:v for k,v in reply['files'].items() if v != sources[k]}
            require(changed, 'no change')
            for value in changed.values():
                require(isinstance(value, str) and value.strip() and chr(0) not in value
                        and len(value.encode()) <= 81920, 'invalid file or over 80 KiB; narrow the change')
            reply = dict(files=changed)
        peers.event('work', 'verified', lane, role)
        if not research:
            peers.approve('review', dict(task=task,originals=sources,candidate=reply), lane, reviewer)
        return reply

    results = [None]*len(roles)
    with ThreadPoolExecutor(max_workers=len(roles)) as pool:
        futures = {pool.submit(worker, i+1, task):i for i, task in enumerate(plan['tasks'])}
        try:
            for completed in as_completed(futures):
                results[futures[completed]] = completed.result()
        except BaseException:
            peers.cancel.set()
            for pending in futures:
                pending.cancel()
            raise
    if research:
        return research_review(peers, plan, roles, results)
    files = {k:v for r in results for k,v in r['files'].items()}
    require(len(encode(files)) <= 160000, 'combined candidates too large; split tasks into smaller plans')
    return dict(state='reviewed_candidates', files=files)


def bound(folder, head):
    snap = load(folder/'plan.json')
    require(digest(snap) == head == load(folder/'approved.json'), 'head mismatch')
    require(snap.get('scope') == binding(snap['plan'],folder), 'session or selection changed; replan')
    roles, originals = prepare(snap['plan'])
    require(digest(originals) == snap['originals'] and roles == snap['roles'], 'source or role drift')
    return snap, originals


def go(folder, head):
    snap, originals = bound(folder, head)
    save(folder/'reserved.json', head)
    peers = Peers(folder, snap['images'], 2+len(snap['roles'])*3, True)
    plan, roles = snap['plan'], snap['roles']
    try:
        peers.approve('confirm', brief(plan, roles, head))
        bound(folder, head)
        result = collect(peers, plan, roles, originals)
        bound(folder, head)
        require(not (folder/'STOP').exists(), 'stopped')
        require(len(encode(result)) <= 524288, 'result too large; reduce claims or split tasks')
        save(folder/'result.json', result)
        peers.event('result', 'running')
        return dict(state=result['state'], path=str(folder/'result.json'),
                    result_hash=digest(result), calls=peers.calls)
    except BaseException:
        peers.event('result','anchor')
        raise


def finish(folder, head, result_hash, status):
    snap, _ = bound(folder, head)
    result = load(folder/'result.json')
    require(digest(result) == result_hash and status in ('verified','anchor'), 'invalid result')
    if status == 'verified' and result['state'] == 'reviewed_candidates':
        require(load(folder/'integrated.json') == result_hash, 'integration missing')
    require(status == 'anchor' or not (folder/'STOP').exists(), 'stopped')
    save(folder/'finished.json', dict(head=head, result=result_hash, status=status))
    peers = Peers(folder, snap['images'], 2+len(snap['roles'])*3, True)
    peers.event('result',status)
    return dict(state=status)


def integrate(folder, head, result_hash):
    import checks
    snap, originals = bound(folder, head)
    plan, roles = snap['plan'], snap['roles']
    result = load(folder/'result.json')
    require(digest(result) == result_hash and result['state'] == 'reviewed_candidates'
            and plan['mode']=='code' and not (folder/'finished.json').exists()
            and not (folder/'STOP').exists(), 'integration scope')
    save(folder/'testing.json', result_hash)
    peers = Peers(folder, snap['images'], 2+len(roles)*3, True)
    peers.calls = 2 + 2*len(roles)
    try:
        peers.event('checks','running')
        report = checks.run(plan['root'], list(originals), result['files'])
        save(folder/'checks.json', report)
        require(report['state'] == 'verified', 'checks incomplete, inspect checks.json')
        peers.event('checks','verified')
        for lane, (_, reviewer) in enumerate(roles, 1):
            peers.approve('final', dict(tasks=plan['tasks'], originals=originals,
                          files=result['files'], checks='passed'), lane, reviewer)
        bound(folder, head)
        save(folder/'integrated.json', result_hash)
        return dict(state='verified_integration', applied=False, calls=peers.calls)
    except BaseException:
        peers.event('result','anchor')
        raise
