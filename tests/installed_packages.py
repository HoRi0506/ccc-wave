"""Exercise the installed runner with real packages, without calling any model."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from package_plan import prepare as fixture


def exercise(home, binary):
    env = dict(os.environ,HOME=str(home),CCC_LIVE_SOCKET='')
    subprocess.run([binary,'setup'],env=env,check=True,stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'),str(scripts)]
    from bench_scope import names
    from bench_tests import run, integrate
    from plan import prepare

    plan = fixture(home/'project')
    plan.pop('titles')
    _, originals = prepare(plan)
    changes = {}
    for index,task in enumerate(plan['tasks']):
        src = task['files'][0]
        changes[src] = originals[src].replace('return unique(items)',
                                              f'return sorted(unique(items),reverse={bool(index)})')
        files = {name:originals[name] for name in names(task)}
        files[src] = changes[src]
        other = plan['tasks'][1-index]['files'][0]
        files[task['tests'][0]] += f"""
    def test_isolated(self):
        import os
        self.assertFalse(os.path.exists({other!r}))
"""
        assert run(files,task['tests'],lambda:False)=='passed'
    assert integrate(plan,originals,changes,lambda:False)['state']=='verified'
    for src in changes:
        broken = {**changes,src:originals[src]}
        assert integrate(plan,originals,broken,lambda:False)['bench']['outcome']=='assertion failed'
    empty = plan['tasks'][1]['tests'][0]
    assert integrate(plan,{**originals,empty:''},changes,lambda:False)['bench']['outcome']=='empty or skipped'
    assert prepare(plan)[1]==originals
    print('PASS separate lanes, relative imports, merged suite, both negative controls, empty module, originals')


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp),sys.argv[1])
