"""Continue one approved addition at the first peer review, never repeat its work."""
import os

from candidate import validate
from child_watch import outstanding
from execution_check import check
from flow import bound, budget
from peers import Peers
from plan import digest, load, require, save
from runner_state import owner


def inspect_gap(folder, snap, originals, frame):
    """Distinguish no request, a persisted pass, and an uncertain in-flight review."""
    reviews = [row for row in frame['rows'] if row[0] == 'review']
    if reviews and reviews[-1][3] != 'anchor':
        return None
    require(not any(os.path.lexists(folder/name) for name in
                    ('result.json','testing.json','checks.json','integrated.json')),
            'unexpected later evidence')
    candidate = validate(load(folder/'work-1.json')['reply'], originals)
    if reviews and not os.path.lexists(folder/'review-1.json'):
        raise ValueError('review outcome unknown; automatic retry blocked')
    mode = 'saved' if reviews else 'unsent'
    check(folder,snap,originals,candidate,frame['calls'],True,review_gap=mode)
    return mode, candidate


def review(folder, head, expected):
    """The original review budget applies. No retries after a model has started."""
    from bench import review as packet
    snap, originals = bound(folder,head)
    require('extension' in snap and load(folder/'reserved.json') == head
            and load(folder/'resumed-go.json')['head'] == head, 'not a resumed addition')
    from addition_resume import open_addition
    from recovery import identity
    from completion import locked
    parent = identity(folder,snap)[0].parent
    with locked(parent):
        require(open_addition(parent,snap['extension']) == folder, 'addition changed')
    with owner(folder,snap,'go'):
        require(not outstanding(folder) and not any(os.path.lexists(folder/name)
                for name in ('STOP','finished.json','reserved-review.json')),
                'stopped or active provider')
        frame = load(folder/'frame.json')
        require([r[3] for r in frame['rows'] if r[0]=='result']==['running'],
                'not awaiting review')
        gap = inspect_gap(folder,snap,originals,frame)
        require(gap and gap[0]=='unsent' and digest(gap[1])==expected,
                'changed or already reviewed')
        candidate = gap[1]
        peers = Peers(folder,snap['images'],budget(snap['plan'],snap['roles']),True)
        save(folder/'reserved-review.json',dict(head=head,candidate=expected))
        try:
            peers.approve('review',packet(snap['plan']['tasks'][0], originals, candidate, None),
                          1,snap['roles'][0][1])
            bound(folder,head)
            with locked(parent):
                require(open_addition(parent,snap['extension']) == folder, 'addition changed')
            require(not (folder/'STOP').exists(), 'stopped')
            result = dict(state='reviewed_candidates',files=candidate['files'])
            check(folder,snap,originals,result,peers.calls,True)
            save(folder/'result.json', result)
            peers.event('result','running')
            return dict(state=result['state'], run=str(folder), head=head,
                        result_hash=digest(result), next_action='finish-trusted', model_calls=1)
        except BaseException:
            peers.event('result','anchor')
            raise
