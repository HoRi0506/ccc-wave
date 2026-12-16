"""Isolated installed viewer with real capability negotiation and simulated approval."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import urlsplit

from active_upgrade import snapshot
from installed_parallel_exit import setup, plan_for, response


def exercise(home, binary):
    setup(home)
    subprocess.run([binary, 'setup'], check=True, stdout=subprocess.DEVNULL)
    import assignment, controller, flow, cgo_peer, dashboard
    plan = plan_for(home/'project', 2)
    expected = [['implementation'], ['repo-map', 'lsp-navigation']]
    plan['tasks'][0]['skills'] = 'auto'
    plan['tasks'][1]['skills'] = expected[1]
    source, table = home/'input', home/'table'
    source.write_text(json.dumps(plan))
    draft = assignment.draft(plan)
    table.write_text(json.dumps(draft))
    server = home/'Library/Application Support/CCC/wave/current/target/ccc-shared/ccc_dashboard'

    def invoke(bundle, role, prompt, stop):
        return response(role['role'], int(role['task_id']))

    with subprocess.Popen([server, home], stdout=subprocess.PIPE, text=True) as viewer:
        try:
            url = viewer.stdout.readline().strip()
            endpoint = str(home/'events')
            os.environ['CCC_LIVE_SOCKET'] = endpoint
            with patch.object(dashboard, 'shared_viewer', return_value=(url,endpoint)), \
                    patch.object(flow, 'images', return_value=[]), patch.object(cgo_peer, 'invoke', invoke):
                controller.dispatch(['ready-assigned', str(source), str(table),
                                     draft['sha256'], str(home/'run')])
            entries = snapshot(urlsplit(url))['entries']
            assert len(entries) == 1
            assert entries[0]['frame']['pulse'].get('skills') == expected, entries[0]['frame']['pulse'].keys()
            print('PASS installed viewer worker skills')
        finally:
            viewer.terminate()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp), str(Path(sys.argv[1]).resolve()))
