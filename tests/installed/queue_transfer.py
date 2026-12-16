"""Exercise real queue registration and ordered recovery with isolated providers."""
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import json
import os


def fixture(root, count):
    if not os.environ.get("TEST_QUEUE_TRANSFER"):
        return
    names = [f'item{i}' for i in range(1, count+1)]
    for name in ('zulu', 'alpha'):
        (root/(name+'.py')).write_text('value = 0\n')
    (root/'test_all.py').write_text(
        'import unittest, zulu, alpha, '+', '.join(names)+'\n'
        'class Check(unittest.TestCase):\n'
        '    def test_values(self):\n'
        "        values = [getattr(item, 'value', 0) for item in ["+', '.join(names)+']]\n'
        '        flags = (zulu.value, alpha.value)\n'
        f'        if values == {[0]*count}: self.assertIn(flags, [(0,1),(1,0)])\n'
        '        else:\n'
        f'            self.assertEqual(values, {list(range(1,count+1))})\n'
        '            self.assertIn(flags, [(0,0),(1,1)])\n')


def register(folder):
    from assignment import draft
    from flow import ready
    from plan import load
    root = Path(load(folder/'plan.json')['plan']['root'])
    for name in ('zulu', 'alpha'):
        task = dict(id=name, kind='implement', size='small', files=[name+'.py'],
                    question='set value to one', done='value equals one')
        plan = dict(mode='code', level='full', root=str(root), tasks=[task],
                    titles=['개발','추가 작업',name,''])
        table = draft(plan)
        with patch('queue_supervisor.await_slot', side_effect=InterruptedError):
            try:
                ready(plan, folder, assignment=(table,table['sha256']), extend=True, enqueue=True)
            except InterruptedError:
                continue
            raise AssertionError('expected queued work')


def verify(parent, head, first):
    import controller, flow, cgo_peer
    from addition_queue import waiting
    from plan import load
    calls = []

    def invoke(bundle, role, prompt, stop):
        calls.append(role['role'])
        if role['role'] == 'work':
            name, = json.loads(prompt)['input']['sources']
            return uuid4().hex, dict(files={name:'value = 1\n'})
        return uuid4().hex, dict(verdict='pass',findings=[])

    keys = waiting(parent.parent)
    assert len(keys) == 2 and waiting(parent) == keys[1:]
    command = ['next-assigned', str(parent), head]
    assert controller.dispatch(['queue-clean-preview',str(parent)])['positions'] == []
    try:
        controller.dispatch(['withdraw',str(parent.parent),keys[1]])
    except ValueError:
        pass
    else:
        raise AssertionError('withdrawal on superseded revision')
    with patch.object(cgo_peer, 'invoke', invoke):
        for i, name in enumerate(('zulu','alpha')):
            if i:
                packet = parent/('.queue-'+keys[1])/'handoff.json'
                original = packet.read_bytes()
                data = load(packet)
                data['child']['titles'][2] = 'different'
                packet.write_text(json.dumps(data))
                try:
                    controller.dispatch(command)
                except ValueError:
                    pass
                else:
                    raise AssertionError('changed handoff accepted')
                finally:
                    packet.write_bytes(original)
                assert waiting(parent)==keys[1:]
            result = controller.dispatch(command) if i else first
            folder = Path(result['run'])
            assert load(folder/'result.json')['files'] == {name+'.py':'value = 1\n'}
            assert waiting(parent) == keys[i+1:]
            if not i:
                try:
                    controller.dispatch(command)
                except ValueError:
                    pass
                else:
                    raise AssertionError('advanced before review')
            args = folder, result['head'], result['result_hash']
            assert flow.integrate(*args)['state'] == 'verified_integration'
            assert flow.finish(*args,'clear')['state'] == 'verified'
        assert controller.dispatch(command)['state'] == 'drained'
        assert calls == ['final','odyssey','confirm','work','review','final'], calls
        pin = controller.dispatch(['preview-additions',str(parent),head])['sha256']
        assert controller.dispatch(['test-additions-trusted',str(parent),head,pin])['state']=='verified'


def orphan(folder):
    from plan import load
    if os.environ.get('TEST_QUEUE_HOLD'):
        from addition_queue import store
        from completion import locked
        from queue_lease import lease
        key = 'a'*64
        with locked(folder):
            with lease(folder, key, load(folder/'reserved.json'), [], False):
                store(folder, 0, [key])
