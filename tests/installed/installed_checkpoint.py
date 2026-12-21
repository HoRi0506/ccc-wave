"""Exercise watched process loss before/after saving a reviewed addition."""
import contextlib
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4

from installed_parallel_exit import setup


def invoke(bundle, role, prompt, stop):
    if role['role']=='work':
        name, = json.loads(prompt)['input']['sources']
        return uuid4().hex, dict(files={name:'value = 1\n'})
    return uuid4().hex, dict(verdict='pass', findings=[])


def child(home, phase, args):
    setup(home)
    import controller, flow, peers, cgo_peer
    event = peers.Peers.event
    save = peers.save
    receipt_path = None

    def interrupt_receipt(path):
        (home/'receipt-interrupt.json').write_text(
            json.dumps(dict(phase=phase,receipt=str(path))))
        os.kill(os.getpid(),signal.SIGKILL)
        signal.pause()

    def save_receipt(path, obj):
        target = receipt_path is not None and Path(path)==receipt_path
        if target and phase=='truncated':
            Path(path).write_bytes(b'{')
            interrupt_receipt(path)
        if target and phase=='incomplete':
            save(path,{})
            interrupt_receipt(path)
        if target and phase=='before_receipt':
            interrupt_receipt(path)
        result = save(path,obj)
        if target and phase=='after_receipt':
            interrupt_receipt(path)
        return result

    def interrupt(self, stage, status, lane=0, role=None):
        nonlocal receipt_path
        if stage=='review' and status=='running':
            receipt_path = self.folder/'review-1.json'
        if phase=='saved' and stage=='review' and status=='verified':
            os.kill(os.getpid(),signal.SIGKILL)
            signal.pause()
        ordinal = event(self,stage,status,lane,role)
        if phase=='uncertain' and stage=='review' and status=='running':
            os.kill(os.getpid(),signal.SIGKILL)
            signal.pause()
        if stage == phase or (phase in ('changed','wrong_owner') and stage=='result'):
            if status == ('running' if stage=='result' else 'verified'):
                if phase=='changed':
                    (self.folder/'result.json').write_text('{"state":"reviewed_candidates","files":{}}')
                if phase=='wrong_owner':
                    (self.folder/'queue-watch.json').write_text('{}')
                os.kill(os.getpid(),signal.SIGKILL)
                signal.pause()
        if phase=='integration' and (self.folder/'integrated.json').exists():
            os.kill(os.getpid(),signal.SIGKILL)
            signal.pause()
        return ordinal

    with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'invoke',invoke), \
            patch.object(peers.Peers,'event',interrupt),patch.object(peers,'save',save_receipt):
        result = controller.dispatch(args,watch_id=os.environ['CCC_QUEUE_WATCH'])
        if phase=='integration':
            flow.integrate(Path(result['run']),result['head'],result['result_hash'])
        raise AssertionError('did not interrupt')


def exercise(home, binary, phase):
    setup(home)
    subprocess.run([binary,'setup'],check=True,stdout=subprocess.DEVNULL)
    import assignment, controller, ccc_preview, cgo_peer, flow
    from plan import load
    if phase == 'work':
        import hashlib
        from odyssey_host import image_digest
        fixture = home/'multi-block.bin'
        data = b'x' * (2 * 1024 * 1024) + b'last byte'
        fixture.write_bytes(data)
        with patch.object(Path, 'read_bytes', side_effect=AssertionError('whole image read')):
            assert image_digest(fixture) == hashlib.sha256(data).hexdigest()
            fixture.write_bytes(data[:-1])
            assert image_digest(fixture) != hashlib.sha256(data).hexdigest()
    project = home/'project'
    project.mkdir()
    parent = home/'run'
    for name in ('main','extra'):
        (project/(name+'.py')).write_text('value = 0\n')
    (project/'test_all.py').write_text(
        'import unittest, main, extra\nclass Check(unittest.TestCase):\n'
        '    def test_all(self): self.assertIn(main.value+extra.value, (1,2))\n')

    def args(name):
        task = dict(id=name,kind='implement',size='small',files=[name+'.py'],
                    question='set value to one',done='value equals one')
        source = dict(root=str(project),mode='code',level='full',tasks=[task],
                      titles=['개발','중단 회수',name,''])
        draft = assignment.draft(source)
        src, table = home/name,home/(name+'.table')
        src.write_text(json.dumps(source))
        table.write_text(json.dumps(draft))
        return [str(src),str(table),draft['sha256'],str(parent)]

    with patch.object(flow,'images',return_value=[]),patch.object(cgo_peer,'invoke',invoke):
        root = controller.dispatch(['run-assigned',*args('main')])
        runner = home/'checkpoint.py'
        runner.write_text("import sys\nfrom pathlib import Path\n"
            f"sys.path.insert(0,{str(Path(__file__).parent)!r})\n"
            "from installed_checkpoint import child\n"
            f"child(Path({str(home)!r}),{phase!r},sys.argv[2:])\n")
        output = io.StringIO()
        with patch.object(ccc_preview,'__file__',str(runner)), contextlib.redirect_stdout(output), \
                patch.object(cgo_peer,'invoke',
                             side_effect=AssertionError('unexpected provider')) as blocked:
            code = controller.main(['watch-assigned',*args('extra')])
            result = json.loads(output.getvalue())
            if phase in ('before_receipt','after_receipt'):
                receipt_path = parent/'addition-1/review-1.json'
                marker = load(home/'receipt-interrupt.json')
                assert marker==dict(phase=phase,receipt=str(receipt_path)), marker
                if phase=='before_receipt':
                    assert not receipt_path.exists()
                else:
                    receipt = load(receipt_path)
                    assert receipt['role']==load(receipt_path.parent/'plan.json')['roles'][0][1]
                    session = load(receipt_path.parent/'sessions'/receipt['session'])
                    assert session==dict(stage='review',lane=1), session
                    assert receipt['reply']==dict(verdict='pass',findings=[]), receipt
            command = ['resume-addition',str(parent),root['head']]
            if phase=='integration':
                assert code==1
                result = controller.dispatch(command)
            elif phase in ('changed','wrong_owner','uncertain','before_receipt',
                           'truncated','incomplete'):
                assert code==1 and result['state']=='anchor', result
                if phase in ('uncertain','before_receipt'):
                    assert 'automatic retry blocked' in result['reason'], result
                if phase in ('truncated','incomplete'):
                    assert load(home/'receipt-interrupt.json')['phase']==phase
                blocked.assert_not_called()
                assert not (parent/'addition-1/resumed-go.json').exists()
                return
            else:
                assert code==0, result
            assert result['model_calls']==0
            try:
                controller.dispatch(command)
            except ValueError:
                pass
            else:
                raise AssertionError('duplicate resume')
        folder = Path(result['run'])
        if phase=='work':
            assert result['next_action']=='review-addition'
            review = ['review-addition',str(folder),result['head'],result['candidate_hash']]
            with patch.object(cgo_peer,'invoke',side_effect=invoke) as provider:
                try:
                    controller.dispatch(review[:-1]+['0'*64])
                except ValueError:
                    pass
                else:
                    raise AssertionError('changed work accepted')
                (parent/'STOP').touch()
                try:
                    controller.dispatch(review)
                except ValueError:
                    pass
                else:
                    raise AssertionError('parent stop ignored')
                finally:
                    (parent/'STOP').unlink()
                result = controller.dispatch(review)
                assert result['model_calls']==1
                try:
                    controller.dispatch(review)
                except (ValueError, FileExistsError):
                    pass
                else:
                    raise AssertionError('duplicate review')
                assert provider.call_count==1 and provider.call_args.args[1]['role']=='review'
        params = folder,result['head'],result['result_hash']
        if phase=='integration':
            assert result['next_action']=='finish'
        else:
            assert result['next_action']=='finish-trusted'
        command = ['finish-trusted', str(folder), *params[1:]]
        try:
            controller.dispatch(command[:-1] + ['0'*64])
        except ValueError:
            pass
        else:
            raise AssertionError('untrusted hash accepted')
        assert controller.dispatch(command)['state']=='verified'
        assert controller.dispatch(command)['replayed']
        assert load(folder/'frame.json')['calls']==4
        assert len(list((folder/'sessions').iterdir()))==4


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1]=='case':
        with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
            exercise(Path(tmp),sys.argv[2],sys.argv[3])
            print('PASS',sys.argv[3])
    else:
        for phase in ('work','saved','uncertain','review','result','changed','wrong_owner','integration',
                      'before_receipt','after_receipt','truncated','incomplete'):
            subprocess.run([sys.executable,'-B',__file__,'case',sys.argv[1],phase],check=True)
