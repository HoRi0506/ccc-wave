"""Offline summary of real call pairs, crossover samples and CLI resource traces."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acceptance.cache_balance import weighted
from acceptance.map_savings import compare
from acceptance.linux_pair import paired
from acceptance.soak_window import drift
from acceptance.session_drift import drift as mean_change


def validate(condition):
    if not condition:
        raise ValueError('Incomplete or inconsistent trial evidence')


def read(path):
    return json.loads(path.read_bytes())


def cache(path):
    samples = [json.loads(line) for line in path.read_text().splitlines()]
    totals = samples.pop()
    if samples and 'selected' in samples[0]:
        metadata = samples.pop(0)
        validate(0 < len(metadata['selected'])+1 < metadata['total'])
        validate(set(samples.pop(0)) == {'A','B'})
    validate(all(r['valid'] is True for r in samples))
    result = weighted([(r['case'], r['usage']['input'], r['usage']['cached']) for r in samples])
    validate(result is not None)
    for name, (cached, count) in result.items():
        summary = totals[name]
        validate((summary['cached'], summary['inputs'], summary['calls']) == (cached, count, 4))
    report = {key: dict(inputs=n, cached=c, hit=round(100*c/n, 2)) for key, (c,n) in result.items()}
    saved, uncached, delta = compare(report['A'], report['B'])
    return dict(**report, inputs_saved=saved, uncached_saved=uncached, cached_delta=delta)


def memory(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    validate(rows.pop() == {'recovered': [1, 2]})
    validate(len(rows) >= 4 and all(r[0] == i and len(r) == 5 for i,r in enumerate(rows)))
    validate(all(a[1] < b[1] for a,b in zip(rows, rows[1:])))
    samples = [(r[2],r[4]) for r in rows]
    return dict(rounds=len(rows), seconds=rows[-1][1], mean_changes=mean_change(rows),
                peak_changes=drift(samples, len(rows)//4), storage=max(r[4] for r in rows))


def cross_review(run):
    """Inspect one completed run and, if applicable, its directly reused lanes."""
    plan = read(run/'plan.json')
    validate(read(run/'finished.json')['status'] == 'verified')
    validate(read(run/'odyssey-0.json')['reply']['verdict'] == 'pass')
    events = []
    for lane in range(1, len(plan['plan']['tasks'])+1):
        source = run
        if not (run/f'work-{lane}.json').exists():
            validate(lane in plan['assignment']['carry']['lanes'])
            source = run.parent
        work = read(source/f'work-{lane}.json')
        review = read(source/f'review-{lane}.json')
        final = read(run/f'final-{lane}.json')
        validate(work['ordinal'] < review['ordinal'])
        validate(review['reply']['verdict'] == final['reply']['verdict'] == 'pass')
        validate(review['role']['provider'] == final['role']['provider'])
        for stage, record in [('work',work),('review',review)]:
            events.append((stage, record['role']['provider'], lane))
    validate(paired(events))
    return dict(lanes=len(events)//2, opposite_reviews=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('run', 'cache', 'memory'):
        parser.add_argument('--'+flag, type=Path)
    args = parser.parse_args()
    print(json.dumps({k: fn(getattr(args,k)) for k,fn in
                      [('run',cross_review), ('cache',cache), ('memory',memory)] if getattr(args,k)}))
