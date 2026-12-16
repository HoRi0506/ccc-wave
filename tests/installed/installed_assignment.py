"""Portable offline cready smoke test with no model binaries on PATH."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def exercise(home, binary):
    env = dict(HOME=str(home),PATH='/usr/bin:/bin',CODEX_THREAD_ID='offline')
    def cli(*args, success=True):
        proc = subprocess.run([binary,*args],env=env,capture_output=True)
        assert (proc.returncode==0)==success, (args,proc.stderr,proc.stdout[:140])
        return proc.stdout
    cli('setup')
    viewer = home/'Library/Application Support/CCC/dashboard'
    before = {p.name:p.stat().st_mtime_ns for p in viewer.glob('*')}
    roles = json.loads(cli('wave','roles'))['roles']
    assert len({r['id'] for r in roles})==6
    assert all('instructions' not in r for r in roles)
    assert json.loads(cli('wave','roles','planner'))['instructions']
    graph = home/'preview.json'
    nodes = [dict(id='final', depends_on=['logic','cases']), dict(id='logic'), dict(id='cases')]
    graph.write_text(json.dumps(nodes))
    view = json.loads(cli('wave','preview-graph',graph))
    assert view['dispatchable'] is False and view['model_calls'] == 0
    assert view['nodes'][0]['receives'] == ['logic','cases']
    nodes[1]['depends_on'] = ['final']
    graph.write_text(json.dumps(nodes))
    cli('wave','preview-graph',graph,success=False)
    project = home/'example'
    project.mkdir()
    tasks = []
    for name,kind,size in [('logic','repair','large'),('cases','tests','small')]:
        (project/(name+'.py')).write_text('pass')
        tasks.append(dict(id=name,kind=kind,size=size,files=[name+'.py'],
                          skills='auto', question='Check order',done='Order is stable'))
    plan = home/'plan.json'
    plan.write_text(json.dumps(dict(mode='code',level='full',tasks=tasks,
                                    repair=True,root=str(project))))
    table = home/'table.json'
    table.write_bytes(cli('wave','assign',plan))
    result = json.loads(table.read_bytes())
    assert result['table']['model_calls']==0 and not result['table']['dispatchable']
    assert [n['skills'] for n in result['table']['nodes']] == [
        ['systematic-debugging', 'verification-evidence'], ['test-design', 'verification-evidence']]
    verify = ('wave','check-assign',plan,table,result['sha256'])
    assert json.loads(cli(*verify))['state']=='consistent'
    env['CODEX_THREAD_ID'] = 'different'
    assert json.loads(cli(*verify,success=False))['state']=='anchor'
    assert before == {p.name:p.stat().st_mtime_ns for p in viewer.glob('*')}
    print('PASS offline catalog, selected prompt, draft, consistency and session rejection')


if __name__=='__main__':
    with TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp),str(Path(sys.argv[1]).resolve()))
