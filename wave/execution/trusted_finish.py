"""Chain existing checks for one explicitly trusted result. Never apply files."""
import os

from addition_queue import waiting
from extensions import completed
from plan import load, require, digest


def run(folder, head, result_hash):
    from flow import bound, integrate, finish
    from completion import current
    from runner_state import observe
    snap, _ = bound(folder, head)
    current(folder, snap)
    result = load(folder/'result.json')
    require(snap['plan']['mode'] == 'code' and result['state'] == 'reviewed_candidates'
            and digest(result) == result_hash and observe(folder) == 'idle'
            and not waiting(folder) and not os.path.lexists(folder/'STOP')
            and not os.path.lexists(folder/'interrupted.json'), 'trusted finish unavailable')
    completed(folder, head)
    if not os.path.lexists(folder/'integrated.json'):
        require(not os.path.lexists(folder/'testing.json'), 'inspect previous integration')
        integrate(folder, head, result_hash)
    # A parent still needs explicit trust in the entire merged set.
    return finish(folder, head, result_hash, 'clear')
