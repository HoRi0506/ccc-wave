"""Bind an offline assignment to one reviewed Wave execution."""
from assignment import compile_plan
from plan import encode, require, digest, load
from role_catalog import instructions


def resolve(source, supplied, expected):
    legacy = isinstance(supplied, dict) and supplied.get('table', {}).get('schema') == 'wave.assignment.v2'
    draft,plan,roles,originals = compile_plan(source, legacy=legacy)
    require(expected==draft['sha256'] and encode(supplied)==encode(draft),
            'assignment changed, prepare again')
    table = draft['table']
    if len(table['groups']) > 1:
        require(not plan.get('workbench'), 'dependent workbench not supported')
    return dict(source=source,draft=draft),plan,roles,originals


def recheck(snapshot):
    record = snapshot['assignment']
    draft = record['draft']
    _,plan,roles,originals = resolve(record['source'],draft,draft['sha256'])
    require(plan==snapshot['plan'],'assigned plan drift')
    return roles,originals


def packet(record, stage, lane, role, data):
    if not record:
        return data
    from worker_policy import read
    draft = record['draft']
    table = draft['table']
    require(read()==table['policy'],'worker policy changed, replan')
    if lane:
        node = table['nodes'][lane-1]
        category = 'worker' if stage in ('work','explore') else 'reviewer'
        agent = node['candidates'][node['selected']-1][category]
        context = {k:node[k] for k in ('id','kind','size','done','scope_key','selected')}
    else:
        agent = table['odyssey']
        context = {k:table[k] for k in ('nodes','planner','odyssey','groups','policy','max_calls')}
        if table.get('schema') == 'wave.assignment.v3':
            data = dict(data, max_calls=table['max_calls'])
        context['purpose'] = ('Review proposed assignments before authorization. Worker eligibility '
                              'is declared only. No runtime substitution. The host validates receipts.')
    if not lane and 'carry' in record:
        context['reuse'] = record['carry']
        context['retry'] = ('Reuse the prior peer-approved candidate for that 1-based lane only. '
                            'Run the other lane, merged tests and fresh final reviews for both.')
        if 'lanes' in record['carry']:
            context['retry'] = ('Reuse only the listed 1-based peer-approved lanes. Run all '
                                'others, merged tests and fresh final reviews for every lane.')
    if len(table['nodes']) > 2:
        context['execution'] = ('Groups are dependency depths, not barriers. At most two uncollected '
            'jobs. Each job starts after all direct predecessors pass peer review. Only their '
            'reviewed changed files are provided read-only. Host tests all merged changes before '
            'fresh opposite-provider final reviews. Selection is 1-based.')
    elif len(table['groups']) > 1:
        context['execution'] = ('Process groups in order. After peer approval only, provide the '
            'changed files as read-only task.reviewed_inputs to the dependent worker and reviewer. '
            'Predecessor approval is review only. Stop on failure. The host selects fixed checks '
            'from the project and runs them on a merged copy for ALL lanes before final review. '
            'The tests array lists workbench fixtures only, never commands. Selection is 1-based.')
    require(all(agent[key]==role[key] for key in ('provider','model','effort')),
            'assigned profile mismatch')
    return dict(data,assignment=dict(sha256=draft['sha256'],context=context,
                role_id=agent['id'],instructions=instructions(agent['id'])))


def approved(folder,snap,head):
    from flow import brief
    from plan import selection
    role = selection('claude',True)
    data = brief(snap['plan'],snap['roles'],head)
    expected = packet(snap['assignment'],'odyssey',0,role,data)
    item = load(folder/'odyssey-0.json')
    if 'single_review' in snap:
        from approval_policy import check_session
        check_session(folder, item)
    require(item['request']==digest(expected) and item['role']==role
            and item['reply']==dict(verdict='pass',findings=[]) and item['ordinal']==1,
            'missing Odyssey assignment approval')
