"""Offline cready draft. No provider probing, approvals, dispatch or source writes."""
from pathlib import Path
import re

from assignment_rules import rank
import worker_policy
import worker_tier
from plan import require, digest, load, prepare, text, encode
from role_catalog import catalog, describe, instructions
from session_scope import active, allowed, session

META = {'skills','id','kind','size','done','depends_on','brief','tier','graph_candidates'}


def _ready_rows(needs):
    if not 1 <= len(needs) <= 8:
        return None
    if any(dep not in needs for deps in needs.values() for dep in deps):
        return None
    numbers = {key: i for i, key in enumerate(needs)}
    return [sum(1 << numbers[dep] for dep in deps)
            for deps in needs.values()]


def _ready_mask(rows, done):
    lo = sum(row << (8 * i) for i, row in enumerate(rows[:4]))
    hi = sum(row << (8 * i) for i, row in enumerate(rows[4:]))
    try:
        from native_metrics import call
        mask = call('ccc_ready', len(rows), lo, hi, done, 0)
        if type(mask) is not int or not 0 <= mask < (1 << len(rows)):
            return None
        for i, row in enumerate(rows):
            eligible = not (done & (1 << i)) and (row & done) == row
            if bool(mask & (1 << i)) != eligible:
                return None
        return mask
    except Exception:
        return None


def order(tasks):
    needs = {}
    for task in tasks:
        key = task.get('id')
        require(isinstance(key,str) and re.fullmatch(r'[a-z][a-z0-9_-]{0,47}',key)
                and key not in needs,'unique task ID required')
        deps = task.get('depends_on',[])
        require(isinstance(deps,list) and all(isinstance(d,str) for d in deps)
                and len(set(deps))==len(deps),'invalid dependencies')
        needs[key] = set(deps)
    rows = _ready_rows(needs)
    ids = list(needs) if rows is not None else []
    stages = []
    while needs:
        mask = None
        if rows is not None:
            done = sum(1 << i for i, key in enumerate(ids) if key not in needs)
            mask = _ready_mask(rows, done)
        if mask is None:
            ready = [key for key,deps in needs.items() if not deps]
        else:
            ready = [key for i, key in enumerate(ids) if mask & (1 << i)]
        require(ready,'cycle or unknown dependency')
        stages.append(ready)
        needs = {key:deps.difference(ready) for key,deps in needs.items() if key not in ready}
    return stages


def pair(item,policy):
    worker,provider,reviewer = item
    opposite = 'claude' if provider=='codex' else 'codex'
    work = describe(worker,provider)
    work.update(policy[provider])
    review = describe(reviewer,opposite)
    require(work['role']=='worker' and review['role']=='reviewer'
            and work['provider']!=review['provider'],'invalid worker or reviewer')
    return dict(worker=work,reviewer=review)


def lane(task, scope, policy):
    if 'brief' in task:
        from public_labels import valid_brief
        require(valid_brief(task['brief']), 'invalid public task brief')
    kind,size = task.get('kind'),task.get('size')
    preferred = task.get('provider')
    require('provider' not in task or preferred is not None,'invalid provider')
    require(size in ('small','large'),'invalid task size')
    try:
        choices = [pair(entry,policy) for entry in rank(kind,size,
                   preferred if preferred is not None else policy[size])]
        selected = worker_policy.select_rank(policy,choices)
    except ValueError:
        raise ValueError('invalid or unavailable worker choice') from None
    reason = 'explicit provider' if preferred else size+' task policy'
    if selected==2:
        reason += ', primary unavailable and fallback explicitly allowed'
    node = dict(id=task['id'],kind=kind,size=size,done=text(task.get('done')),
                depends_on=task.get('depends_on',[]),reason=reason,
                candidates=choices,selected=selected,auto_fallback=False,
                scope_key=digest([scope,task['id']]),session_policy='fresh per call',
                files=task.get('files'),tests=task.get('tests',[]),context=task.get('context',[]))
    executable = {k:v for k,v in task.items() if k not in META}
    executable['provider'] = choices[selected-1]['worker']['provider']
    from agent_skills import bind
    bind(task, node, executable)
    if 'graph_candidates' in task:
        question = executable.get('question')
        require(isinstance(question,str) and question.isprintable() and
                len(question)<=4096,'code-graph question exceeds skill guidance budget')
    return node,executable


def compile_plan(plan, *, legacy=False):
    from flow import budget
    require(isinstance(plan,dict) and plan.get('mode')=='code','code plan required')
    tasks = plan.get('tasks')
    require(isinstance(tasks,list) and 1<=len(tasks)<=8 and
            all(isinstance(t,dict) for t in tasks),'expected one to eight tasks')
    worker_tier.validate(tasks, legacy=legacy)
    require(isinstance(plan.get('root'),str),'project root required')
    identity = session()
    require(identity,'missing conversation identity')
    record = active()
    allowed(plan['root'],record)
    groups = order(tasks)
    scope = digest([identity,record,plan])
    from worker_graph import enrich
    tasks, graph_bindings = enrich(tasks, plan['root'], legacy=legacy)
    if graph_bindings:
        # Bind enriched questions and all source hashes, including omitted candidates.
        scope = digest([scope,graph_bindings])
    policy = worker_policy.read()
    nodes,normalized = zip(*(lane(task,scope,policy) for task in tasks))
    clean = {k:v for k,v in plan.items() if k!='titles'}
    clean['tasks'] = list(normalized)
    roles,originals = prepare(clean, assigned=True)
    if not legacy:
        from workload_hint import resize
        adjusted = resize(tasks, originals)
        if adjusted != tasks:
            nodes, normalized = zip(*(lane(task,scope,policy) for task in adjusted))
            clean['tasks'] = list(normalized)
            roles, originals = prepare(clean, assigned=True)
    for profiles in roles:
        profiles[0] = policy[profiles[0]['provider']]
    if not legacy:
        worker_tier.apply(adjusted, nodes, roles, plan['root'])
    main = describe('planner','codex')
    odyssey = describe('claude-odyssey','claude')
    selected = {main['id'],odyssey['id']}
    for node,profiles in zip(nodes,roles):
        primary = node['candidates'][node['selected']-1]
        for key,profile in zip(('worker','reviewer'),profiles):
            require(all(primary[key][k]==v for k,v in profile.items()),'profile mismatch')
            selected.add(primary[key]['id'])
    for name in selected:
        instructions(name)
    table = dict(schema='wave.assignment.v2' if legacy else 'wave.assignment.v3',policy=policy,state='prepared_only',dispatchable=False,
                 model_calls=0,availability='user-declared, not probed',odyssey_review='pending',
                 planner=main,odyssey=odyssey,catalog_hash=digest(catalog()),
                 scope_hash=scope,sources_hash=digest(originals),groups=groups,
                 max_calls=budget(clean,roles) - int(not legacy),max_parallel=min(2,max(map(len,groups))),
                 repair_limit=int(clean.get('repair',False)),nodes=list(nodes))
    return dict(table=table,sha256=digest(table)),clean,roles,originals


def draft(plan):
    return compile_plan(plan)[0]


def command(args):
    if args==['policy']:
        return dict(path=str(worker_policy.PATH),defaults=worker_policy.defaults(),
                    effective=worker_policy.read(),model_calls=0)
    if args==['roles']:
        return dict(roles=catalog(),model_calls=0)
    if args[0]=='roles' and len(args)==2:
        return dict(id=args[1],instructions=instructions(args[1]),model_calls=0)
    if args[0]=='assign' and len(args)==2:
        return draft(load(Path(args[1])))
    if args[0]=='check-assign' and len(args)==4:
        source = load(Path(args[1]))
        expected = draft(source)
        supplied = load(Path(args[2]))
        require(expected['sha256']==args[3] and encode(supplied)==encode(expected),
                'assignment changed, prepare again')
        from check_readiness import planned
        return dict(state='consistent',dispatchable=False,model_calls=0,
                    test_readiness=planned(source))
    raise ValueError('invalid offline command')
