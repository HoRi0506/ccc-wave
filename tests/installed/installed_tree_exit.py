"""Real parent + addition executors, fake providers, pipe-driven interruption."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from installed_parallel_exit import setup


def executor(home, name):
    setup(home)
    import flow, cgo_peer, assignment
    parent = home/'run'
    task = dict(id=name, kind='implement', size='small', files=[name+'.py'],
                question='update value', done='value equals one')
    plan = dict(root=str(home/'project'), mode='code', level='full', tasks=[task],
                titles=['개발','동시 중단',name,''])
    table = assignment.draft(plan)

    def invoke(bundle, role, prompt, stop):
        if role['role'] == 'work':
            print('working',flush=True)
            sys.stdin.readline()
            raise AssertionError('unexpected release')
        return uuid4().hex, dict(verdict='pass', findings=[])

    with patch.object(flow, 'images',return_value=[]), patch.object(cgo_peer,'invoke',invoke):
        approval = flow.ready(plan, parent, assignment=(table,table['sha256']), extend=name=='extra')
        flow.go(Path(approval.get('run',parent)),approval['head'])


def exercise(home, binary, together):
    setup(home)
    subprocess.run([binary,'setup'],check=True,stdout=subprocess.DEVNULL)
    import controller
    from plan import load
    parent = home/'run'
    parent.mkdir(mode=0o700)
    (home/'project').mkdir()
    children = []
    try:
        for name in ('main','extra'):
            (home/'project'/(name+'.py')).write_text('value = 0\n')
            proc = subprocess.Popen([sys.executable,'-B',__file__,'child',str(home),name],
                                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            children.append(proc)
            assert proc.stdout.readline().strip() == 'working'
        children[0].kill()
        children[0].wait()
        command = ['recover', str(parent)]
        if not together:
            report = controller.dispatch(command)
            assert report['addition_states'][0]['runner']=='running'
            assert 'next_run' not in report
        children[1].kill()
        children[1].wait()
        report = controller.dispatch(command)
        assert 'next_run' not in report
        assert report['addition_states']==[dict(position=1,runner='interrupted',
                                                  children_remaining=False,result='anchor')]
        assert report['addition_hold']['next_action']=='collect_additions'
        assert report == controller.dispatch(command)
        for path in (parent, parent/'addition-1'):
            assert load(path/'interrupted.json')['phase']=='go'
            assert not (path/'revision-2').exists() and not (path/'finished.json').exists()
        print('PASS', 'both interrupted' if together else 'live child preserved',
              'interrupted child reclaimed once')
    finally:
        for proc in children:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1]=='child':
        executor(Path(sys.argv[2]),sys.argv[3])
    elif sys.argv[1]=='case':
        with TemporaryDirectory(dir='/tmp' if sys.platform == 'linux' else '/private/tmp') as tmp:
            exercise(Path(tmp), sys.argv[2], sys.argv[3]=='both')
    else:
        for mode in ('staggered','both'):
            subprocess.run([sys.executable,'-B',__file__,'case',sys.argv[1],mode],check=True)
