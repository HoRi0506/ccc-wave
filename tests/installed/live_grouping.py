"""Opt-in end-to-end CCC comparison using only a temporary two-file fixture."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acceptance.batch_delta import delta

EXPECTED = {'east.py': 'EAST = 31', 'west.py': 'WEST = 47'}


def experiment(entry, merged):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        root = base/'src'
        root.mkdir()
        for name in EXPECTED:
            (root/name).write_text(name[:-3].upper()+' = 0\n')
        (root/'test_values.py').write_text(
            'import unittest, east, west\nclass Test(unittest.TestCase):\n'
            '    def test_values(self): self.assertEqual((east.EAST,west.WEST),(31,47))\n')
        groups = [list(EXPECTED)] if merged else [[name] for name in EXPECTED]
        tasks = [dict(id=names[0][:-3], kind='implement', size='small', provider='codex',
                      files=names, skills='auto', done='Merged unittest checks EAST=31 and WEST=47.',
                      question='Replace each entire assigned file with exactly one line: '+
                      ', '.join(name+' -> '+EXPECTED[name] for name in names)+
                      '. No other changes. Host owns test_values.py, runs unittest on merged '
                      'candidates and checks both constants. No repair, no application.')
                 for names in groups]
        plan, table, run = base/'plan', base/'table', base/'run'
        plan.write_text(json.dumps(dict(mode='code',level='full',root=str(root),
                                        repair=False,tasks=tasks)))
        def call(*args):
            data = subprocess.check_output(['/usr/bin/python3','-EsB',entry,'wave',*args],
                                           env=dict(os.environ,CCC_LIVE_SOCKET=''),cwd=base)
            return json.loads(data)
        proposal = call('preview-grouping',plan)
        if not merged and not proposal['pairs']:
            raise ValueError('split fixture not eligible')
        draft = call('assign',plan)
        table.write_text(json.dumps(draft))
        call('check-assign',plan,table,draft['sha256'])
        start = monotonic()
        ready = call('ready-assigned',plan,table,draft['sha256'],run)
        if ready.get('state') != 'ready' or ready['odyssey']['verdict'] != 'pass':
            raise ValueError(ready['odyssey']['findings'])
        result = call('go' if merged else 'watch-go',run,ready['head'])
        files = json.loads((run/'result.json').read_text())['files']
        if {key:value.strip() for key,value in files.items()} != EXPECTED:
            raise ValueError('unexpected changes, skipping execution')
        receipt = call('finish-trusted',run,ready['head'],result['result_hash'])
        elapsed = round((monotonic()-start)*1000)
        frame = json.loads((run/'frame.json').read_text())
        pulse = frame['pulse']
        cost = None
        if (pulse['measured_cost_calls'] == frame['calls']
                and all(type(x) is int and x >= 0 for x in pulse['costs'] if x is not None)):
            cost = sum(x for x in pulse['costs'] if x is not None)
        return dict(calls=frame['calls'],cost=cost,milliseconds=elapsed,
                    correct=receipt['state']=='verified',delivery=receipt['delivery'])


if __name__ == '__main__':
    if len(sys.argv)!=3 or sys.argv[1]!='--live':
        raise SystemExit('--live path/to/ccc_preview.py (up to 11 calls without recovery)')
    entry = Path(sys.argv[2]).resolve(strict=True)
    split = experiment(entry,False)
    print(json.dumps(split),flush=True)
    merged = experiment(entry,True)
    print(json.dumps(merged),flush=True)
    print(json.dumps(delta(split,merged)))
