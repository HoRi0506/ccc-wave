"""Two independent installed clients, real SSE, synthetic providers and lost sends.

Optional second argument: a matching test viewer built for a non-production
loopback port. Enables persisted two-session restart checks."""
import json
import multiprocessing as mp
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import urlsplit
from http.client import HTTPConnection
from link_drop import disconnected_viewer


def worker(home, viewer, barrier, lane):
    thread = '00000000-0000-7000-8000-00000000000'+('1' if lane=='first' else '2')
    sessions = home/'.codex/sessions/2026/01/01'
    sessions.mkdir(parents=True,exist_ok=True)
    profile = ('gpt-6.3-astra','medium') if lane=='first' else ('gpt-6.1-sol','high')
    payload = dict(model=profile[0],effort=profile[1])
    (sessions/f'rollout-date-{thread}.jsonl').write_text(
        json.dumps(dict(type='turn_context',payload=payload))+'\n')
    os.environ.update(HOME=str(home), CODEX_HOME=str(home/'.codex'), CODEX_THREAD_ID=thread, CCC_SESSION_ID=thread,
                      CCC_LIVE_SOCKET=viewer[1])
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'), str(scripts)]
    import cgo_peer
    import controller
    import dashboard
    import flow
    import pending_delivery
    from cgo_live import Live
    from plan import load

    def dispatch(*args):
        return controller.dispatch(list(map(str,args)))

    def invoke(bundle,role,prompt,stop):
        from run_resources import _observer
        _observer.get().live.data['pulse']['rss_sample'] = [511410176, 14]
        from cgo_usage import observe
        usage = dict(input_tokens=100,output_tokens=8)
        if role['provider']=='codex':
            usage['cached_input_tokens']=40
        else:
            usage.update(input_tokens=50,cache_creation_input_tokens=10,cache_read_input_tokens=40,
                         cache_creation=dict(ephemeral_1h_input_tokens=10))
        observe(role['provider'],json.dumps(dict(type='turn.completed',usage=usage)).encode())
        stage = role['role']
        if stage == 'work':
            barrier.wait(timeout=20)
            files = json.loads(prompt)['input']['sources']
            assert list(files)==[lane+'.py']
            return stage,dict(files={lane+'.py':'x=2\n'})
        return stage,dict(verdict='pass',findings=[])

    for mode in ('shared', 'separate'):
        project = home/('shared' if mode=='shared' else lane)
        run = home/(mode+'-'+lane)
        plan = home/(run.name+'.json')
        question = 'change constant'
        if os.environ.get('CCC_TEST_DELIVERY_STORAGE') == '1' and lane == 'first':
            question += ' Check these cases: ' + ', '.join('case '+str(i) for i in range(140))
        plan.write_text(json.dumps(dict(mode='code',level='full',root=str(project),
            tasks=[dict(provider='codex',question=question,files=[lane+'.py'])])))
        with patch.object(flow,'images',return_value=[]), patch.object(cgo_peer,'invoke',invoke):
            result = dispatch('run',plan,run)
            params = (run,result['head'],result['result_hash'])
            dispatch('test-trusted',*params)
        assert load(run/'frame.json')['pulse']['costs'][0] == 4480
        calls = load(run/'frame.json')['calls']
        original = Live._send
        dropped = []
        def fail_once(obj, sock, raw):
            if not dropped or mode=='separate':
                dropped.append(True)
                raise OSError('test datagram loss')
            return original(obj,sock,raw)
        with patch.object(dashboard,'shared_viewer',return_value=viewer), patch.object(
                cgo_peer,'invoke',side_effect=AssertionError('model replay')):
            if mode=='separate':
                for n in range(5):
                    pending_delivery.note(home/f'vanished-{lane}-{n}',{},'pending')
            disconnect = mode == 'separate' and lane == 'second'
            if disconnect:
                with disconnected_viewer() as cuts:
                    outcome = dispatch('finish',*params,'clear')
                assert len(cuts) == 2
            else:
                with patch.object(Live,'_send',fail_once):
                    outcome = dispatch('finish',*params,'clear')
            assert outcome['state']=='verified' and not outcome['replayed']
            before = (run/'finished.json').read_bytes()
            if mode=='shared':
                assert len(dropped)==1 and outcome['delivery']=='confirmed',outcome
            else:
                assert len(dropped)==(0 if disconnect else 2) and outcome['delivery']=='pending',outcome
                assert not (run/'delivery.json').exists()
                with patch.dict(os.environ):
                    del os.environ['CCC_LIVE_SOCKET']
                    import ccc_preview
                    from contextlib import redirect_stdout
                    from io import StringIO
                    with patch.object(ccc_preview, 'existing_viewer', return_value=viewer), patch.object(
                            sys, 'argv', ['ccc_preview.py','csetup','dashboard']), redirect_stdout(StringIO()):
                        assert ccc_preview.main() == 0
                assert not list(pending_delivery.directory().iterdir())
            assert load(run/'delivery.json') == dict(head=params[1], result=params[2], delivery='confirmed')
            from run_archive import preview
            assert preview(run, 0)['state'] == 'eligible'
            with patch.object(Live,'_send',side_effect=AssertionError('duplicate send')):
                answer=dispatch('sync',run)
                assert answer==dict(state='verified',delivery='confirmed',replayed=True),answer
            for invalid in [dict(CODEX_THREAD_ID='foreign'), {}]:
                with patch.dict(os.environ,invalid):
                    try:
                        if invalid:
                            dispatch('sync',run)
                        else:
                            dispatch('finish',*params,'anchor')
                    except ValueError:
                        pass
                    else:
                        raise AssertionError('conflicting completion accepted')
            assert (run/'finished.json').read_bytes()==before
            assert load(run/'frame.json')['calls']==calls
            assert (project/(lane+'.py')).read_text()=='x=1\n'


def exercise(home, binary, restart_viewer=None):
    env=dict(os.environ,HOME=str(home))
    env.pop('CCC_DASHBOARD_KEY_FILE',None)
    subprocess.run([binary,'setup'],env=env,check=True,stdout=subprocess.DEVNULL)
    root=home/'Library/Application Support/CCC/wave/current'
    for name in ['shared','first','second']:
        folder=home/name
        folder.mkdir()
        for module in ('first','second'):
            (folder/(module+'.py')).write_text('x=1\n')
        (folder/'test_result.py').write_text(
            'import unittest, first, second\nclass Check(unittest.TestCase):\n'
            '    def test_one(self): self.assertEqual(first.x+second.x,3)\n')
    if restart_viewer:
        env['CCC_DASHBOARD_KEY_FILE']=str(home/'Library/Application Support/CCC/dashboard/key')
    def start():
        viewer = restart_viewer or root/'target/ccc-shared/ccc_dashboard'
        return subprocess.Popen([viewer,home],stdout=subprocess.PIPE,env=env,text=True)
    server=start()
    try:
        url=server.stdout.readline().strip()
        viewer=(url,str(home/'events'))
        ctx=mp.get_context('spawn')
        barrier=ctx.Barrier(2)
        children=[ctx.Process(target=worker,args=(home,viewer,barrier,lane))
                  for lane in ('first','second')]
        for p in children:
            p.start()
        for p in children:
            p.join()
        assert all(p.exitcode==0 for p in children)
        port=urlsplit(url).port
        def read(key, path='/events'):
            client=HTTPConnection('127.0.0.1',port,timeout=3)
            client.request('GET',path,headers={'Authorization':'Bearer '+key})
            with client.getresponse() as res:
                if res.status!=200:
                    return res.status
                data=next(json.loads(l[6:]) for l in res if l.startswith(b'data: '))
                return res.getheader('X-CCC-Resume'),data
        token=urlsplit(url).fragment
        resume,snapshot=read(token)
        assert resume and token!=resume
        assert read(resume)[1]==snapshot
        assert read(resume,'/accounts/reveal')==403 and read('invalid')==403
        frames=[entry['frame'] for entry in snapshot['entries']]
        for f in frames:
            pulse=f['pulse']
            assert pulse['call_counts']==[0,0,0], pulse  # mocked invoke never spawns a CLI
            assert pulse['handoff']=='dispatched'
            assert not any(r[0]=='confirm' for r in f['rows'])
            assert pulse['memory'] == [488,14] and 'rss_sample' not in pulse, pulse
            assert pulse['targets']==[[0,20,1]],pulse
            assert pulse['audit']=='pass' and pulse['reason']=='none'
            assert pulse['usage']==[400,32,160],pulse
            assert len(pulse['timings'])==len(f['rows'])
            assert all(isinstance(ms,int) and start is None for ms,start in pulse['timings'])
        assert {tuple(f['pulse']['orchestrator']) for f in frames} == {
            ('gpt-6.3-astra','medium'), ('gpt-6.1-sol','high')}
        assert len({(f['session'],tuple(f['pulse']['orchestrator'])) for f in frames})==2
        assert len({f['session'] for f in frames})==2
        assert len({f['id'] for f in frames})==len(frames)==4
        assert all([r[3] for r in f['rows'] if r[0]=='result']==['verified'] for f in frames)
        if restart_viewer:
            assert port != 49364, 'use the isolated test viewer'
            server.terminate()
            server.wait()
            (home/'events').unlink(missing_ok=True)
            server=start()
            assert server.stdout.readline().strip()==url
            recovered=read(token)[1]
            def identity(data):
                return sorted((f['session'], f['id'], f['rows'])
                              for f in (entry['frame'] for entry in data['entries']))
            assert identity(recovered)==identity(snapshot)
            print('PASS viewer restart preserves both sessions, four requests and stage states')
        if os.environ.get('CCC_TEST_DELIVERY_STORAGE') == '1':
            from delivery_storage import verify
            verify(home, binary)
            assert read(token)[1] == snapshot
            print('PASS replay, selected cleanup, restore and unchanged board')
        print('PASS two clients, shared and separate projects, lost delivery, setup replay, reload')
    finally:
        server.terminate()
        server.wait()


if __name__=='__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/tmp' if sys.platform == 'linux' else '/private/tmp') as tmp:
        exercise(Path(tmp),Path(sys.argv[1]).resolve(),
                 Path(sys.argv[2]).resolve() if len(sys.argv)>2 else None)
