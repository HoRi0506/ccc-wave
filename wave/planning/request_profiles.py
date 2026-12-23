"""Validate and apply request-local role profiles without changing policy."""

_KEYS = frozenset(('codex_worker', 'claude_worker', 'codex_reviewer',
                   'claude_reviewer', 'odyssey'))
_FIELDS = frozenset(('model', 'effort'))
_CODEX_MODELS = ('gpt-6.1-sol', 'gpt-6.2-sol')
_CLAUDE_MODEL = 'claude-opus-5-6'


def _profile(profile, values, role, audit=False):
    provider = profile['provider']
    model = values.get('model', profile['model'])
    effort = values.get('effort', profile['effort'])
    if provider == 'codex' and role in ('worker', 'reviewer'):
        efforts = ('xhigh',) if role == 'reviewer' or audit else ('high', 'xhigh')
        choices = '; '.join(model_name + ' (' + ', '.join(efforts) + ')'
                            for model_name in _CODEX_MODELS)
        if 'model' in values:
            from codex_catalog import available
            models = available()
            if not isinstance(models, dict):
                raise ValueError('invalid Codex model catalog')
            choices = '; '.join(
                model_name + ' (' + ', '.join(
                    level for level in efforts if level in models[model_name]) + ')'
                for model_name in _CODEX_MODELS
                if model_name in models and
                any(level in models[model_name] for level in efforts)) or 'none'
            if (model not in _CODEX_MODELS or model not in models or
                    effort not in efforts or effort not in models[model]):
                raise ValueError('unavailable Codex role profile; alternatives: ' + choices)
        elif model not in _CODEX_MODELS or effort not in efforts:
            raise ValueError('invalid Codex role profile; alternatives: ' + choices)
    elif provider == 'claude':
        efforts = {'worker': ('medium', 'high'), 'reviewer': ('high',),
                   'odyssey': ('high', 'xhigh')}[role]
        if model != _CLAUDE_MODEL or effort not in efforts:
            raise ValueError('invalid Claude role profile; alternatives: ' +
                             _CLAUDE_MODEL + ' (' + ', '.join(efforts) + ')')
    else:
        raise ValueError('unsupported provider for role override')
    result = dict(profile)
    result.update(values)
    return result


def apply(plan, nodes, roles, odyssey, legacy):
    if 'role_overrides' not in plan:
        return
    overrides = plan['role_overrides']
    if not isinstance(overrides, dict):
        raise ValueError('role_overrides must be a dict')
    if legacy:
        raise ValueError('role_overrides require v3')
    tasks = plan['tasks']
    if plan.get('tier') == 'auto' or any(task.get('tier') == 'auto' for task in tasks):
        raise ValueError('role_overrides cannot be combined with auto tier')
    if set(overrides) - _KEYS:
        raise ValueError('invalid role_overrides key; allowed: ' + ', '.join(sorted(_KEYS)))
    for key, values in overrides.items():
        if (not isinstance(values, dict) or not values or
                set(values) - _FIELDS or
                any(not isinstance(value, str) or not value for value in values.values())):
            raise ValueError(key + ' must contain only nonempty model and/or effort strings')
    if not overrides:
        return
    if len(tasks) != len(nodes) or len(nodes) != len(roles):
        raise ValueError('role profile lane count mismatch')
    used = set()
    pending = []
    for task, node, lane_roles in zip(tasks, nodes, roles):
        if len(lane_roles) != 2:
            raise ValueError('expected worker and reviewer profiles')
        audit = (task.get('tier') == 'audit' or task.get('kind') == 'audit' or
                 node.get('tier') == 'audit')
        selected = node['selected']
        if (type(selected) is not int or
                not 1 <= selected <= len(node['candidates'])):
            raise ValueError('invalid selected role candidate')
        candidates = []
        for index, candidate in enumerate(node['candidates']):
            updated = dict(candidate)
            for role in ('worker', 'reviewer'):
                profile = candidate[role]
                key = profile['provider'] + '_' + role
                if key in overrides:
                    if profile.get('role') != role:
                        raise ValueError('role override descriptor mismatch')
                    updated[role] = _profile(profile, overrides[key], role, audit)
                    if index == selected - 1:
                        used.add(key)
                else:
                    _profile(profile, {}, role, audit)
            candidates.append(updated)
        primary = candidates[selected - 1]
        profiles = list(lane_roles)
        for index, role in enumerate(('worker', 'reviewer')):
            key = primary[role]['provider'] + '_' + role
            if key in overrides:
                profiles[index] = dict(lane_roles[index])
                profiles[index].update(overrides[key])
        pending.append((node, lane_roles, candidates, profiles))
    updated_odyssey = None
    if 'odyssey' in overrides:
        if odyssey['provider'] != 'claude':
            raise ValueError('Odyssey requires Claude')
        updated_odyssey = _profile(odyssey, overrides['odyssey'], 'odyssey')
        used.add('odyssey')
    unused = set(overrides) - used
    if unused:
        raise ValueError('unused role_overrides: ' + ', '.join(sorted(unused)))
    for node, lane_roles, candidates, profiles in pending:
        node['candidates'] = candidates
        lane_roles[0], lane_roles[1] = profiles
    if updated_odyssey is not None:
        odyssey.update(updated_odyssey)
