"""Read-only smoke check for a trusted, completed two-provider CCC run without retries.

Use python3 tests/installed/audit_mixed_run.py RUN. This checks local consistency,
not provider identity or payment. No source, session keys or prompts are printed.
"""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acceptance.stage_audit import valid
from acceptance.usage_audit import summarize


def audit(folder):
    def load(name):
        return json.loads((folder / (name + '.json')).read_text())

    frame = load('frame')
    pulse = frame['pulse']
    finished, delivery, result = load('finished'), load('delivery'), load('result')
    encoded = json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    if (finished['status'] != 'verified' or delivery['delivery'] != 'confirmed'
            or finished['head'] != delivery['head']
            or finished['result'] != hashlib.sha256(encoded).hexdigest()):
        raise ValueError('result or delivery mismatch')
    if (frame['calls'] != 7 or pulse['call_counts'] != [7, 7, 7]
            or pulse['audit'] != 'pass' or finished['result'] != delivery['result']):
        raise ValueError('incomplete run')
    candidates = result['files']
    calls = {}
    sessions = set()
    owners = {}
    for row, cost in zip(frame['rows'], pulse['costs'], strict=True):
        stage, lane, turn, status = row[:4]
        if turn or status != 'verified':
            raise ValueError('requires a clean run')
        if stage in ('checks', 'result'):
            continue
        receipt = load(f'{stage}-{lane}')
        provider = receipt['role']['provider']
        if provider not in ('codex', 'claude') or receipt['ordinal'] in calls:
            raise ValueError('unexpected receipt')
        sessions.add(receipt['session'])
        calls[receipt['ordinal']] = (provider, stage, lane, cost)
        if stage == 'work':
            files = receipt['reply']['files']
            if not files or any(candidates.get(k) != v for k,v in files.items()):
                raise ValueError('candidate mismatch')
            owners[lane] = provider
        elif receipt['reply']['verdict'] != 'pass':
            raise ValueError('missing pass')
    if len(sessions) != 7 or set(calls) != set(range(1, 8)):
        raise ValueError('missing call or session')
    ordered = [calls[i] for i in sorted(calls)]
    if not valid([(stage, lane) for _, stage, lane, _ in ordered]):
        raise ValueError('unexpected stage order')
    if set(owners.values()) != {'codex', 'claude'} or ordered[0][0] != 'claude':
        raise ValueError('expected mixed workers and Claude Odyssey')
    for provider, stage, lane, _ in ordered:
        if stage in ('review','final') and owners[lane] == provider:
            raise ValueError('same-provider review')
    return summarize([(provider, stage, cost) for provider, stage, _, cost in ordered])


if __name__ == '__main__':
    print(json.dumps(audit(Path(sys.argv[1]))))
