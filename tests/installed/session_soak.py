"""Paced CLI samples and independent paired crash tests. No model calls."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import time

from cli_rss import sample


def prepare(binary, home, env):
    subprocess.run([binary, 'setup'], env=env, check=True, stdout=subprocess.DEVNULL)
    project = home/'src'
    project.mkdir()
    (project/'a.py').write_text('x=1\n')
    task = dict(id='one', question='Set x to two', done='x is two',
                kind='implement', size='small', files=['a.py'], skills='auto')
    plan = home/'plan'
    plan.write_text(json.dumps(dict(mode='code', level='full', root=str(project), tasks=[task])))
    return [('scan', project), ('assign', plan)]


def measure(binary, home, rounds, interval):
    env = dict(os.environ, HOME=str(home), CCC_LIVE_SOCKET='')
    commands = prepare(binary, home, env)
    start = time.monotonic()
    for i in range(rounds):
        # This paces new samples, never interrupts an outstanding execution.
        time.sleep(max(0, start+i*interval-time.monotonic()))
        rss = []
        for j in range(8):
            env['CODEX_THREAD_ID'] = f'trial-{j}'
            for cmd, arg in commands:
                size, data = sample([str(binary), 'wave', cmd, str(arg)], env)
                if cmd == 'assign':
                    assert data['table']['model_calls'] == 0 and data['table']['nodes'][0]['skills']
                rss.append(size)
        parent = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        storage = sum(f.stat().st_size for f in home.rglob('*') if f.is_file())
        yield [i, round(time.monotonic()-start, 2), sum(rss)/len(rss),
               parent * (1024 if sys.platform == 'linux' else 1), storage]


def recover(binary, lane):
    runner = Path(__file__).with_name('installed_parallel_exit.py')
    env = dict(os.environ, TEST_AUTO_RECOVERY='1', CCC_LIVE_SOCKET='')
    text = subprocess.check_output([sys.executable, '-B', runner, 'case', binary,
                                    '3', str(lane), 'review'], env=env, text=True)
    if f'PASS 3 lanes, interrupted review, recovered {lane}, reused {3-lane}' not in text:
        raise ValueError('missing recovery evidence')
    return lane


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('--rounds', type=int, default=241)
    parser.add_argument('--interval', type=float, default=30)
    args = parser.parse_args()
    if not __debug__ or args.rounds < 4 or args.interval < 0:
        parser.error('enable assertions, use at least four rounds and a nonnegative interval')
    binary = args.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        for row in measure(binary, Path(tmp).resolve(), args.rounds, args.interval):
            print(json.dumps(row), flush=True)
    with ThreadPoolExecutor(2) as pool:
        print(json.dumps(dict(recovered=list(pool.map(lambda lane: recover(binary, lane), [1, 2])))))
