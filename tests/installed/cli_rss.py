"""Run fresh real CLI processes with eight synthetic identities, without model calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def sample(argv, env):
    with tempfile.TemporaryFile() as output:
        pid = os.posix_spawn(argv[0], argv, env,
                             file_actions=[(os.POSIX_SPAWN_DUP2, output.fileno(), 1)])
        _, status, usage = os.wait4(pid, 0)
        if status or usage.ru_maxrss <= 0:
            raise RuntimeError(f'child status {status}, rss {usage.ru_maxrss}')
        output.seek(0)
        return usage.ru_maxrss * (1024 if sys.platform == 'linux' else 1), json.load(output)


def measure(binary, home, count):
    env = dict(os.environ, HOME=str(home), CCC_LIVE_SOCKET='')
    subprocess.run([binary,'setup'], env=env, check=True, stdout=subprocess.DEVNULL)
    project = home/'example'
    project.mkdir()
    (project/'a.py').write_text('x=1\n')
    (project/'a.c').write_text('int x=1;\n')
    plan = home/'plan'
    task = dict(id='pair',question='Set x to two',done='Both values are two',
                kind='implement',size='small',files=['a.py','a.c'],skills='auto')
    plan.write_text(json.dumps(dict(mode='code',level='full',root=str(project),tasks=[task])))
    start = time.monotonic()
    rows = dict(scan=[],assign=[])
    for i in range(count):
        env['CODEX_THREAD_ID'] = f'trial-{i%8}'
        for cmd, arg in [('scan',project),('assign',plan)]:
            size, data = sample([str(binary),'wave',cmd,str(arg)],env)
            if cmd == 'scan':
                assert data['test_readiness']['missing'] == ['CMakeLists.txt']
            else:
                assert data['table']['model_calls'] == 0 and data['table']['nodes'][0]['skills']
            rows[cmd].append(size)
    return dict(pairs=count, elapsed=round(time.monotonic()-start,2), rss=rows)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(measure(Path(sys.argv[1]).resolve(),Path(tmp).resolve(),int(sys.argv[2]))))
