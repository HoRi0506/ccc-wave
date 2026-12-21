"""One fresh approval after an interrupted assigned execution. Never apply or finish."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from plan import digest, load, require
from recovery_policy import retryable

try:
    from native_metrics import call as _native_call
except Exception:  # Optional accelerator: the Python decision below is authoritative.
    _native_call = None

_REJECT, _PROCEED, _HOLD = 0, 1, 2


def _recovery_gate(held, transfer):
    """Return 2 to hold for additions, 1 to proceed, or 0 to reject.

    Later evidence is read only when every earlier condition passed; unread flags are 0.
    """
    addition = 'addition_hold' in held
    exited = clear = following = False
    if addition and not transfer:
        expected = _HOLD
    else:
        exited = held.get('reason') == 'runner_exit'
        clear = exited and held.get('children_remaining') is False
        following = clear and 'next_run' in held
        expected = _PROCEED if clear and (following or transfer) else _REJECT
    if _native_call is None:
        return expected
    try:
        action = _native_call('ccc_recovery_gate', int(addition), int(transfer),
                              int(exited), int(clear), int(following))
    except Exception:  # A failed accelerator never changes the Python decision.
        return expected
    return action if type(action) is int and action == expected else expected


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
    gate = _recovery_gate(held, transfer)
    if gate == _HOLD:
        return dict(state='anchor', reason='additional_assignments',
                    addition_hold=held['addition_hold'])
    require(gate == _PROCEED, 'provider still running or exit not confirmed')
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
