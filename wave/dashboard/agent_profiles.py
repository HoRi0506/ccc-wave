"""Optional planned/dispatched model telemetry. Fixed identifiers only, never raw roles.

Each profile is [stage, lane, turn, planned model, planned effort, dispatched model],
keyed by the first three fields of its dashboard row. Dispatched effort stays in row[5].
"""

PROVIDERS = {'gpt-6.1-sol':'codex', 'gpt-6.1-terra':'codex', 'claude-opus-5-5':'claude',
             'claude-opus-5-6':'claude', 'claude-sonnet-5-6':'claude'}
ROW_MODELS = {'codex':'sol', 'claude':'opus'}
EFFORTS = ('medium', 'high', 'xhigh')
STAGES = ('odyssey', 'confirm', 'work', 'review', 'final')
SEATS = {'work':0, 'review':1, 'final':1}


def _model(value):
    return isinstance(value, str) and value in PROVIDERS


def _known(role):
    """Return (model, effort) only when the whole role is on the allowlist."""
    if not isinstance(role, dict):
        return None
    model, effort = role.get('model'), role.get('effort')
    if not _model(model) or effort not in EFFORTS or role.get('provider') != PROVIDERS[model]:
        return None
    return model, effort


def _valid(item):
    if not isinstance(item, list) or len(item) != 6:
        return False
    stage, lane, turn, model, effort, dispatched = item
    if stage not in STAGES or any(type(v) is not int or v < 0 for v in (lane, turn)):
        return False
    planned_ok = (model == '' and effort == '') or (_model(model) and effort in EFFORTS)
    return planned_ok and _model(dispatched)


def _row(rows, key):
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, (list, tuple)) and len(row) >= 6 and list(row[:3]) == key:
                return row
    return None


def planned(roles, stage, lane):
    """Planned [model, effort], or two empty strings when the plan does not say."""
    seat = SEATS.get(stage)
    if seat is None or type(lane) is not int or not isinstance(roles, (list, tuple)):
        return ['', '']
    if not 1 <= lane <= len(roles):
        return ['', '']
    pair = roles[lane-1]
    if not isinstance(pair, (list, tuple)) or len(pair) <= seat:
        return ['', '']
    return list(_known(pair[seat]) or ('', ''))


def record(peers, stage, lane, status, role):
    """Record a real dispatch. Other statuses never create or change a profile."""
    if status != 'running' or stage not in STAGES:
        return
    data = getattr(getattr(peers, 'live', None), 'data', None)
    pulse = data.get('pulse') if isinstance(data, dict) else None
    turn = getattr(peers, 'turn', None)
    if not isinstance(pulse, dict) or not callable(turn):
        return
    key = [stage, lane, turn(stage, lane)]
    prior = pulse.get('profiles')
    kept = [p for p in prior if _valid(p) and p[:3] != key] if isinstance(prior, list) else []
    known = _known(role)
    # An unrecognized rerun drops the old entry instead of leaving a stale model.
    if known and _row(data.get('rows'), key) is not None:
        item = [*key, *planned(getattr(peers, 'planned_roles', None), stage, lane), known[0]]
        if _valid(item):
            kept.append(item)
    if kept:
        pulse['profiles'] = kept
    else:
        pulse.pop('profiles', None)


def visible(profiles, rows):
    """Copy the valid profiles that agree with an existing row's provider and effort."""
    if not isinstance(profiles, list):
        return []
    shown = []
    for item in profiles:
        if not _valid(item):
            continue
        row = _row(rows, item[:3])
        if row is not None and row[4] == ROW_MODELS[PROVIDERS[item[5]]] and row[5] in EFFORTS:
            shown.append(list(item))
    return shown
