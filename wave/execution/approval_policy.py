"""Use one Odyssey decision per new plan. Preserve earlier receipt contracts."""
import re
from plan import load, require


def eligible(snap):
    record = snap.get('assignment')
    from plan_feedback import routed
    if routed(record):
        return True
    plan = snap['plan']
    if (not record or 'carry' in record or 'revision' in snap or 'previous_head' in snap
            or plan['mode'] != 'code' or plan.get('workbench') or len(plan['tasks']) != 1):
        return False
    nodes = record['draft']['table']['nodes']
    return (len(nodes) == 1 and nodes[0]['size'] == 'small' and nodes[0]['selected'] == 1
            and len(nodes[0]['files']) == 1
            and not any(nodes[0][k] for k in ('context', 'tests', 'depends_on')))


def stages(snap):
    if 'review_once' in snap:
        require(snap['review_once'] is True and snap.get('execution_order') is True,
                'invalid review policy')
        return ('odyssey',)
    if 'single_review' not in snap:
        return ('odyssey', 'confirm')
    require(snap['single_review'] is True and eligible(snap), 'invalid single review')
    return ('odyssey',)


def review_input(snap, head):
    from flow import brief
    data = brief(snap['plan'], snap['roles'], head)
    if snap.get('review_once'):
        data['max_calls'] -= 1
        if snap['plan']['mode'] == 'code':
            data['plan'].setdefault('repair', False)
    return data


def check_session(folder, item):
    require(type(item) is dict, 'invalid receipt')
    session = item.get('session')
    require(isinstance(session, str) and re.fullmatch('[a-f0-9]{64}', session)
            and type(item.get('ordinal')) is int
            and load(folder/'sessions'/session) == dict(stage='odyssey', lane=0)
            and not (folder/'confirm-0.json').is_symlink()
            and not (folder/'confirm-0.json').exists(), 'invalid Odyssey session')
