"""Return Odyssey decisions to the caller. Only a bound approval can start work."""
from plan import load
from assignment_summary import summarize
from dispatch_route import next_command


def routed(record):
    return bool(record and record['draft']['table'].get('schema') == 'wave.assignment.v3')


def feedback(folder, verdict, findings):
    snap = load(folder/'plan.json')
    revision = snap.get('revision', 1)
    action = next_command(revision, len(snap['roles']), snap['plan'].get('workbench', False))
    return dict(recipient='orchestrator', verdict=verdict, findings=findings,
                revision=revision, assignments=summarize(snap['roles']),
                next_action=action if verdict == 'pass' else 'replan-ready-assigned')


class PlanRevision(ValueError):
    def __init__(self, folder, findings):
        super().__init__('revision required: odyssey')
        self.response = dict(state='revise', run=str(folder),
                             odyssey=feedback(folder, 'revise', findings))


def project(peers, stage, status):
    current = getattr(peers, 'review_once', False) or routed(peers.assignment)
    pulse = peers.live.data['pulse']
    if stage == 'odyssey' and status in ('verified', 'revise'):
        if current:
            pulse['handoff'] = 'ready' if status == 'verified' else 'revise'
            return
        if status != 'verified':
            return
    elif current and stage == 'work' and pulse.get('handoff') == 'ready':
        pulse['handoff'] = 'dispatched'
    else:
        return
    for index, (worker, _) in enumerate(peers.planned, 1):
        owner = {'codex': 'sol', 'claude': 'opus'}[worker['provider']]
        peers.live._update('work', index, 0, 'pending', owner, worker['effort'])
