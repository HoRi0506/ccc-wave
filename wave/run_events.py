"""Read-only macOS notifications. Never grant execution authority from display data."""
from contextlib import closing
import os
import select
from plan import load, require


def snapshot(folder):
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
    reason = frame.get('pulse',{}).get('reason','none')
    lanes = [states[i][1] for i in sorted(states)]
    for item in lanes:
        if result=='anchor' and item['status']=='pending':
            item['outcome'] = 'held'
        else:
            item['outcome'] = item['status']
    return dict(seq=frame['seq'],revision=frame['revision'],result=result,
                lanes=lanes,active=active,reason=reason)


def change(folder, after):
    require(hasattr(select,'kqueue'), 'macOS notifications required')
    require(after >= 0, 'invalid sequence')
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
                current = snapshot(folder)
                require(after <= current['seq'], 'sequence from another run')
                if current['seq'] > after or current['result'] in ('verified','anchor'):
                    return current
                events = queue.control(None, 1, None)
                require(not any(e.fflags & removed for e in events), 'run directory removed')
    finally:
        os.close(fd)
