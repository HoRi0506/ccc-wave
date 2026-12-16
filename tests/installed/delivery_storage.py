"""Follow a recovered delivery through opt-in retention in the isolated test home."""
import json
import os
import subprocess


def verify(home, binary):
    script = home/'Library/Application Support/CCC/wave/current/scripts/ccc_preview.py'
    def invoke(*args):
        return json.loads(subprocess.check_output(['/usr/bin/python3', '-EsB', script, *args],
                          env=dict(HOME=str(home), PATH='/usr/bin:/bin', CCC_LIVE_SOCKET=''),
                          text=True))

    run = home/'separate-first'
    others = [home/name/'finished.json' for name in
              ('shared-first', 'shared-second', 'separate-second')]
    before = [p.read_bytes() for p in others]
    files = {p.name:p.read_bytes() for p in run.glob('*.json')}
    assert json.loads(files['delivery.json'])['delivery'] == 'confirmed'
    dest = home/'copies'
    dest.mkdir(mode=0o700)
    assert invoke('wave', 'archive-list', run)['items'][0]['state'] == 'recent'
    for item in [*run.rglob('*'), run]:
        os.utime(item, (1, 1))
    invoke('csetup', 'storage', 'compact', 'on')
    report = invoke('wave', 'archive-compact', dest, run)
    assert report['items'][0]['compaction'] == 'complete', report['items'][0]
    receipt = json.loads((run/'compacted.json').read_text())
    target = home/'recovered-evidence'
    invoke('wave', 'archive-restore', receipt['archive'], receipt['sha256'], target)
    assert all((target/(name+'.record')).read_bytes()==raw for name,raw in files.items())
    assert [p.read_bytes() for p in others] == before
