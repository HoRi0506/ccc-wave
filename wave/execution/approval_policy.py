"""Reuse one Odyssey decision per pinned v3 plan. Preserve earlier receipts."""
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
    if 'single_review' not in snap:
        return ('odyssey', 'confirm')
    require(snap['single_review'] is True and eligible(snap), 'invalid single review')
    return ('odyssey',)


def check_session(folder, item):
    session = item.get('session')
    require(isinstance(session, str) and re.fullmatch('[a-f0-9]{64}', session)
            and type(item.get('ordinal')) is int
            and load(folder/'sessions'/session) == dict(stage='odyssey', lane=0)
            and not (folder/'confirm-0.json').exists(), 'invalid Odyssey session')
