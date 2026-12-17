"""One fresh approval after an interrupted assigned execution. Never apply or finish."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from plan import digest, load, require
from recovery_policy import retryable


def check_retry(folder, previous, frame, reuse, head):
    """Recheck under the same parent lock as reservation, before creating v2."""
    from extensions import branches
    marker = load(folder/'interrupted.json')
    require(marker['head'] == head == digest(previous), 'recovery head changed')
    require(not branches(folder) and 'extension' not in previous, 'collect additions manually')
    require(reuse is not None, 'no validated partial work to carry')
    binding = reuse[0]
    count = len(binding['lanes']) if 'lanes' in binding else 1
    require(retryable(marker['phase'], frame['revision'], count, len(previous['roles'])),
            'automatic recovery requires first partial execution')
    require(frame.get('pulse', {}).get('interruption') == 1, 'missing exit evidence')


def resume(folder, head, owner_pid=None):
    from child_watch import await_children
    from flow import bound, go, ready
    from runner_state import marker
    previous, _ = bound(folder, head)
    record = previous.get('assignment')
    require(record and previous['plan']['mode'] == 'code' and not previous['plan'].get('workbench')
            and previous.get('revision', 1) == 1 and 'extension' not in previous
            and 2 <= len(previous['roles']) <= 8, 'not an eligible assigned run')
    interrupted = marker(folder) or load(folder/'interrupted.json')
    require(interrupted['head'] == head and interrupted['phase'] == 'go'
            and (owner_pid is None or interrupted['pid'] == owner_pid), 'different executor')
    require(not any(os.path.lexists(folder/name) for name in
                    ('STOP','result.json','testing.json','finished.json','revision-2')),
            'stopped, already advanced or already retried')
    held = await_children(folder)
    transfer = False
    if 'addition_hold' in held and not held['addition_hold']['admitted']:
        from queue_handoff import eligible_queue
        from completion import locked
        with locked(folder):
            try:
                transfer = bool(eligible_queue(folder, head))
            except (OSError, ValueError, KeyError, TypeError):
                pass
    if 'addition_hold' in held and not transfer:
        return dict(state='anchor', reason='additional_assignments',
                    addition_hold=held['addition_hold'])
    require(held.get('reason') == 'runner_exit' and held.get('children_remaining') is False
            and ('next_run' in held or transfer), 'provider still running or exit not confirmed')
    table = record['draft']
    approval = ready(record['source'], folder, revised=True,
                     assignment=(table, table['sha256']), recovery_head=head)
    target = Path(approval['run'])
    result = dict(go(target, approval['head']), head=approval['head'], run=str(target),
                  recovered_from=1, restored_queue=len(load(target/'plan.json').get('queue_order', [])))
    if result['restored_queue']:
        from queue_handoff import dispatch_next
        try:
            result['addition'] = dispatch_next(target, approval['head'])
        except (ValueError, OSError, KeyError, TypeError):
            result.update(state='anchor', reason='inspect_recovered_queue')
    return result


def supervise(args):
    import ccc_preview
    from controller import private
    require(len(args) == 2, 'expected RUN HEAD')
    folder = Path(args[0])
    private(folder)
    cmd = [sys.executable, '-EsB', str(Path(ccc_preview.__file__).resolve()), 'wave', 'go', *args]
    with subprocess.Popen(cmd) as owner:
        status = owner.wait()
    if status not in (-signal.SIGKILL, -signal.SIGABRT, -signal.SIGSEGV):
        return status if status >= 0 else 128-status
    ccc_preview.connect_viewer()
    result = resume(folder, args[1], owner.pid)
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get('state') == 'anchor')
