"""Private observations only. Never infer remote billing from a local process."""
def mark(folder, ordinal, phase):
    if ordinal is not None:
        (folder / f'.call-{ordinal}-{phase}').touch(mode=0o600, exist_ok=False)


def counts(folder, frame):
    if 'call_counts' not in frame.get('pulse', {}):
        return None
    started = [i for i in range(1, min(frame['calls'], 255) + 1)
               if (folder / f'.call-{i}-started').is_file()]
    sent = [i for i in started if (folder / f'.call-{i}-sent').is_file()]
    return [len(started), len(sent), sum((folder / f'.call-{i}-saved').is_file() for i in sent)]


def refresh(folder, frame):
    measured = counts(folder, frame)
    if measured is not None:
        frame['pulse']['call_counts'] = measured
