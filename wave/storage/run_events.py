"""Read-only macOS notifications. Never grant execution authority from display data."""
from contextlib import closing
import os
import select
from plan import load, require
from runner_state import observe


def _bound_plan(folder):
    from session_scope import binding
    snap = load(folder/'plan.json')
    require(snap.get('scope') == binding(snap['plan'], folder),
            'session or selection changed')
    return snap


def snapshot(folder):
    snap = _bound_plan(folder)
    runner = observe(folder)
    if runner!='idle' and not (folder/'frame.json').exists():
        frame = dict(rows=[],revision=snap.get('revision',1),seq=0)
    else:
        frame = load(folder/'frame.json')
    states = {}
    active = []
    for stage, lane, turn, status, model, effort in frame['rows']:
        if status=='running' and stage!='result':
            active.append(dict(stage=stage,lane=lane))
        if stage in ('work','review','final'):
            key = (turn, ('work','review','final').index(stage))
            if lane not in states or key > states[lane][0]:
                states[lane] = (key,dict(lane=lane,stage=stage,turn=turn,status=status,
                                         model=model,effort=effort))
    result = next((r[3] for r in frame['rows'] if r[0]=='result'),None)
    if (folder/'interrupted.json').exists():
        runner = 'interrupted'
    if runner=='interrupted':
        result = 'anchor'
        active.clear()
    reason = frame.get('pulse',{}).get('reason','none')
    lanes = [states[i][1] for i in sorted(states)]
    for item in lanes:
        if runner=='interrupted' and item['status']=='running':
            item['outcome'] = 'interrupted'
        elif result=='anchor' and item['status']=='pending':
            item['outcome'] = 'held'
        else:
            item['outcome'] = item['status']
    if runner == 'interrupted':
        for item in lanes:
            if item['stage'] == 'review' and item['status'] in ('anchor', 'running'):
                suffix = '-repair' if item['turn'] else ''
                if not (folder / f"review-{item['lane']}{suffix}.json").exists():
                    item.update(review_outcome='unknown', automatic_retry=False)
    from child_watch import outstanding
    children = outstanding(folder) if runner=='interrupted' else None
    from call_counts import counts
    return dict(call_counts=counts(folder, frame), children_remaining=children,seq=frame['seq'],revision=frame['revision'],result=result,
                lanes=lanes,active=active,runner=runner,
                reason='runner_exit' if runner=='interrupted' else reason)


def change(folder, after):
    require(after >= 0, 'invalid sequence')
    return _wait(folder, after)


def await_runner(folder):
    """Wait for the current runner to leave, never infer success from idle."""
    return _wait(folder, None)


def _wait(folder, after):
    import sys
    if sys.platform == "linux":
        from linux_events import wait_run
        _bound_plan(folder)
        return wait_run(folder, after, snapshot)
    require(hasattr(select,'kqueue'), 'macOS notifications required')
    _bound_plan(folder)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with closing(select.kqueue()) as queue:
            removed = select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME | select.KQ_NOTE_REVOKE
            watch = select.kevent(fd, filter=select.KQ_FILTER_VNODE,
                                  flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                  fflags=removed | select.KQ_NOTE_WRITE)
            # Register before the first read to cover a concurrent frame replacement.
            queue.control([watch], 0, 0)
            while True:
                observe(folder,queue)
                current = snapshot(folder)
                if after is None:
                    if current['runner'] != 'running':
                        return current
                else:
                    require(after <= current['seq'], 'sequence from another run')
                    if current['seq'] > after or current['result'] in ('verified','anchor'):
                        return current
                events = queue.control(None, 1, None)
                require(not any(e.filter==select.KQ_FILTER_VNODE and e.fflags & removed for e in events), 'run directory removed')
    finally:
        os.close(fd)
