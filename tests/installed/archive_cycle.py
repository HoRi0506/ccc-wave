"""Isolated retention, quota, repeat and round-trip test with synthetic records."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from unit.storage.test_run_archive import fixture


def exercise(binary, home):
    env = dict(HOME=str(home), PATH='/usr/bin:/bin', CCC_LIVE_SOCKET='')
    subprocess.run([binary, 'setup'], env=env, check=True, stdout=subprocess.DEVNULL)
    preview = home/'Library/Application Support/CCC/wave/current/scripts/ccc_preview.py'

    def invoke(*args):
        return json.loads(subprocess.check_output(
            ['/usr/bin/python3', '-EsB', preview, *args], env=env, text=True))

    dest = home/'copies'
    dest.mkdir(mode=0o700)
    runs = [home/f'run-{i}' for i in range(64)]
    for i, run in enumerate(runs):
        fixture(run)
        (run/'checks.json').write_text(json.dumps(dict(state='verified', index=i,
                                                      results=['example check passed'] * 900)))
    def batch(group):
        return invoke('wave', 'archive-batch', dest, *group)

    assert batch(runs[:1])['totals']['states'] == {'recent': 1}
    invoke('csetup', 'storage', 'set', '0', '1')
    source = added = restored = 0
    for group in (runs[:32], runs[32:]):
        copied = batch(group)['totals']
        assert copied['states'] == {'copied': 32} and not copied['reclaimed_bytes']
        source += copied['source_bytes']
        added += copied['added_bytes']
        repeated = batch(group)
        assert repeated['totals']['states'] == {'exists': 32}
        assert repeated['totals']['added_bytes'] == 0
        for row, run in zip(repeated['items'], group):
            target = home/(run.name+'-evidence')
            archive = dest/(row['snapshot']+'.gz')
            receipt = invoke('wave', 'archive-restore', archive, row['sha256'], target)
            assert receipt['snapshot'] == row['snapshot']
            for path in run.rglob('*'):
                if path.is_file() and path.name != '.runner.lock':
                    saved = target/(str(path.relative_to(run))+'.record')
                    assert path.read_bytes() == saved.read_bytes()
                    restored += len(saved.read_bytes())
    assert source == restored and added == sum(p.stat().st_size for p in dest.iterdir())
    pad = dest/'occupied'
    with pad.open('xb') as stream:
        stream.truncate(1024**2 - added)
    pad.chmod(0o600)
    extra = home/'extra'
    fixture(extra)
    assert batch([extra])['items'][0]['state'] == 'over_limit'
    # Reuse an existing verified copy, under an opt-in policy in this test home only.
    invoke('csetup', 'storage', 'set', '1', '1')
    selected = runs[0]
    for path in [*selected.rglob('*'), selected]:
        os.utime(path, (1, 1))
    invoke('csetup', 'storage', 'compact', 'on')
    assert batch([selected])['items'][0]['state'] == 'exists'
    original = (selected/'checks.json').read_bytes()
    result = invoke('wave', 'archive-compact', dest, selected)
    assert result['items'][0]['compaction'] == 'complete'
    receipt = json.loads((selected/'compacted.json').read_text())
    assert not (selected/'checks.json').exists()
    invoke('wave', 'archive-restore', receipt['archive'], receipt['sha256'], home/'after')
    assert (home/'after/checks.json.record').read_bytes() == original
    assert all((run/'checks.json').is_file() for run in runs[1:])
    print(json.dumps(dict(selected_net_bytes=result['totals']['net_reduction_bytes'],
                          restored_runs=len(runs), source_bytes=source, added_bytes=added,
                          restored_bytes=restored, reclaimed_bytes=0, quota='held')))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as name:
        exercise(Path(sys.argv[1]).resolve(), Path(name).resolve())
