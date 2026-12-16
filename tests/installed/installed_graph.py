"""Exercise the installed graph pipeline with deterministic provider replies."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4


def exercise(home, binary, viewer=None):
    os.environ.update(HOME=str(home),CODEX_THREAD_ID='graph-test',CCC_LIVE_SOCKET='')
    subprocess.run([binary,'setup'],check=True,stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'),str(scripts)]
    import assignment, flow, controller, dashboard, cgo_peer
    from plan import load
    if viewer:
        os.environ['CCC_LIVE_SOCKET'] = viewer[1]
    root = home/'project'
    root.mkdir()
    deps = [[2,3],[4],[4],[],[1],[1],[5,6],[7]]
    tasks = []
    titles = ['코드 검증','주문 내역 처리','주문 내역 통합','재고 수량 계산','결제 금액 계산',
              '입력값 검증','영수증 작성','배송 정보 정리','주문 결과 확인','통합 테스트 작성']
    for i,parents in enumerate(deps,1):
        name = 'test_order.py' if i==8 else f'item{i}.py'
        (root/name).write_text('# stub\n')
        tasks.append(dict(id=f'item{i}',kind='tests' if i==8 else 'implement',
                          size='small' if i%2 else 'large', files=[name],
                          depends_on=[f'item{k}' for k in parents],question='check order',done='checked'))
    plan = dict(mode='code',level='full',root=str(root),tasks=tasks,repair=True,
                locale='ko',titles=titles)
    source,table = home/'input',home/'table'
    source.write_text(json.dumps(plan))
    data = assignment.draft(plan)
    assert data['table']['max_parallel']==2
    table.write_text(json.dumps(data))
    calls = []

    def invoke(bundle,role,prompt,stop):
        stage,i = role['role'], int(role['task_id'])
        import cgo_usage
        if role['provider']=='codex':
            usage = dict(input_tokens=100,cached_input_tokens=50,output_tokens=5)
            raw = dict(type='turn.completed',usage=usage)
        else:
            usage = dict(input_tokens=10,cache_read_input_tokens=0,
                         cache_creation_input_tokens=90,output_tokens=5)
            raw = dict(usage=usage)
        cgo_usage.observe(role['provider'],json.dumps(raw).encode())
        packet = json.loads(prompt)['input']
        reply = dict(verdict='pass',findings=[])
        calls.append((stage,i))
        if stage in ('work','review'):
            received = packet['task'].get('reviewed_inputs',{})
            assert set(received)==set(tasks[i-1]['depends_on'])
        if stage=='work':
            value = calls.count((stage,i))
            text = f'value = {value}\n'
            if i==8:
                text += 'import unittest\nclass Cases(unittest.TestCase):\n    def test_value(self): self.assertEqual(value,2)\n'
            reply = dict(files={tasks[i-1]['files'][0]:text})
        if stage=='review' and calls.count((stage,i))==1:
            reply = dict(verdict='revise',findings=['use 2'])
        return uuid4().hex, reply

    with patch.object(flow,'images',return_value=[]), patch.object(cgo_peer,'invoke',invoke), \
            patch.object(dashboard,'shared_viewer',return_value=viewer):
        folder=home/'run'
        result=controller.dispatch(['run-assigned',str(source),str(table),data['sha256'],str(folder)])
        head,sha = result['head'],result['result_hash']
        flow.integrate(folder,head,sha)
        outcome=flow.finish(folder,head,sha,'clear')
        assert outcome['state']=='verified'
        if viewer:
            assert outcome['delivery']=='confirmed',outcome
        frame=load(folder/'frame.json')
        assert len(calls)==42 and len(frame['rows'])==44 and frame['pulse']['deps']==deps
        # 20 Codex calls, 20 Claude calls plus the two planning reviews.
        assert frame['pulse']['provider_cache']==[[2000,1000,19000],[2200,0,-19800]]
        assert frame['pulse']['usage']==[4200,210,1000]
        assert frame['pulse']['audit']=='pass' and frame['pulse']['locale']=='ko'
        assert len([c for c in calls if c[0]=='final'])==8
        print('PASS eight tasks, all repaired, two joins, 42 calls, 44 rows')


if __name__=='__main__':
    os.umask(0o077)
    with TemporaryDirectory(dir='/private/tmp') as folder:
        exercise(Path(folder),sys.argv[1])
