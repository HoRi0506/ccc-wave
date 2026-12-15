"""Test the bundled command dispatcher through simulated provider responses."""
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch


def exercise(home, binary):
    os.environ.update(HOME=str(home), CCC_LIVE_SOCKET='', CODEX_THREAD_ID='test-thread')
    subprocess.run([binary, 'setup'], check=True, stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'), str(scripts)]
    import controller
    import flow
    import cgo_peer
    from plan import load

    project = home/'project'
    project.mkdir()
    (project/'test_smoke.py').write_text(
        'import unittest, a, b\nclass Check(unittest.TestCase):\n'
        '    def test_both(self): self.assertEqual((a.x, b.x), (2, 2))\n')
    tasks = []
    for name, provider in [('a.py', 'claude'), ('b.py', 'codex')]:
        (project/name).write_text('x=1\n')
        tasks.append(dict(question='change x', provider=provider, files=[name]))
    plan = home/'input.json'
    plan.write_text(json.dumps(dict(mode='code', level='full', root=str(project),
                                   tasks=tasks, titles=['대화', '한 요청', '왼쪽', '오른쪽'])))
    first = home/'first'
    second = first/'revision-2'
    other = home/'other'
    calls = itertools.count()

    def invoke(bundle, role, prompt, stop):
        i = next(calls)
        result = dict(verdict='pass', findings=[])
        if not i:
            result = dict(verdict='revise', findings=['clarify'])
        if role['role'] == 'work':
            sources = json.loads(prompt)['input']['sources']
            result = dict(files={name:'x=2\n' for name in sources})
        return str(i), result

    def send(*args):
        return controller.dispatch(list(map(str, args)))

    def reject(*args):
        try:
            send(*args)
        except (ValueError, FileExistsError):
            return
        raise AssertionError('unexpected acceptance')

    def frame(run):
        return load(run/'frame.json')

    with patch.object(flow, 'images', return_value=[]), patch.object(cgo_peer, 'invoke', invoke):
        reject('ready', plan, first)
        assert frame(first)['rows'][-1][3] == 'anchor'
        with patch.dict(os.environ, CODEX_THREAD_ID='different-thread'):
            reject('replan-ready', plan, first)
        assert not second.exists()
        head = send('replan-ready', plan, first)['head']
        assert frame(first)['id'] == frame(second)['id']
        assert frame(second)['revision'] == 2
        assert [r for r in frame(second)['rows'] if r[0]=='work'] == [
            ['work', 1, 0, 'pending', 'opus', 'medium'],
            ['work', 2, 0, 'pending', 'sol', 'high']]
        reject('replan-ready', plan, first)
        result = send('go', second, head)
        assert result['state'] == 'reviewed_candidates'
        assert frame(second)['calls'] == 6
        for stage in ('work', 'review'):
            assert sorted((r[1], r[3]) for r in frame(second)['rows'] if r[0]==stage) == [
                (1,'verified'), (2,'verified')]
        send('finish', second, head, result['result_hash'], 'anchor')
        assert frame(second)['revision'] == 2 and frame(second)['id'] == frame(first)['id']
        recovered = send('recover', second)
        assert recovered['revision'] == 2 and recovered['local_results'] == ['result.json']
        assert {r['lane'] for r in recovered['receipts'] if r['stage']=='review'} == {1, 2}
        third = first/'revision-3'
        assert recovered['next_run'] == str(third)
        (second/'STOP').touch()
        reject('replan', plan, second)
        (second/'STOP').unlink()
        again = send('replan', plan, second)
        assert again['run'] == str(third) and again['head'] != head
        assert frame(third)['revision'] == 3 and frame(third)['id'] == frame(first)['id']
        assert frame(third)['calls'] == 6
        reject('recover', second)
        reject('replan', plan, third)
        reject('recover', third)
        send('test-trusted', third, again['head'], again['result_hash'])
        send('finish', third, again['head'], again['result_hash'], 'verified')
        reject('recover', third)
        reject('replan-ready', plan, third)
        assert [r[3] for r in frame(third)['rows'] if r[0]=='result'] == ['verified']
        send('ready', plan, other)
        assert frame(other)['id'] != frame(first)['id']
        reject('replan', plan, other)
        print('PASS rejected plan, two planned lanes, go and finish share one ID, new command distinct')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp), Path(sys.argv[1]).resolve())
