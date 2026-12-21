"""Compare individual planning policies in two installed scripts/wave trees."""
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
from pathlib import Path
import random
import sys
from unittest.mock import patch


def load(root, name):
    spec = spec_from_file_location("parity_" + name, root / (name + ".py"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def profiles(name):
    if name == 'assignment_rules':
        for args in product(('implement','repair','tests','invalid',[]),
                            ('small','large','invalid',None), ('codex','claude',None,{},True)):
            yield 'rank', args
    if name == 'worker_choice':
        states = ('ready','unknown','unavailable',None,False)
        providers = ['codex','claude']
        for order, a, b, flag in product([providers,providers[::-1],[],['codex']*2],
                                         states,states,(True,False,1,None)):
            yield 'choose', (order,dict(codex=a,claude=b),flag)
    if name == 'model_eligibility':
        a, b = 'gpt-6.1-sol','gpt-6.2-sol'
        values = ((),('high',),('xhigh',),['high','xhigh'],['xhigh','high','low'],
                  None,[],True,'high xhigh',{'high','xhigh'})
        for left, right, pref in product(values,values,(a,b,None,'missing',1,[])):
            yield 'choose', ({a:left,b:right},pref)
        for pref in (a,b,None):
            yield 'choose', ({},pref)
    if name == 'plan':
        for args in product(('codex','claude','missing',None), (True,False,0,1,None,[],[1])):
            yield 'selection', args


def graphs():
    rng = random.Random(566)
    for n in range(1,9):
        for repeat in range(160):
            indices = list(range(n))
            rng.shuffle(indices)
            deps = {}
            for i in indices:
                choices = indices if repeat % 3 == 0 else indices[:indices.index(i)]
                deps[i+1] = tuple(j+1 for j in choices if j != i and rng.randrange(3) == 0)
            yield deps
        yield {i:(i%n+1,) for i in range(n,0,-1)}
        yield {i:() for i in range(n,0,-1)}


def topology(name):
    for deps in graphs():
        ids = ['t'+str(i) for i in deps]
        parents = [['t'+str(j) for j in row] for row in deps.values()]
        if name == 'handoff':
            yield '_levels', (ids, parents)
        else:
            yield 'order', ([dict(id=k,depends_on=v) for k,v in zip(ids,parents)],)
    if name == 'assignment':
        for tasks in [[],[dict(id='a')]*2,[dict(id='a',depends_on=['b'])],
                      [dict(id='a',depends_on=['a','a'])],[dict(id='0')],
                      [dict(id='x'+str(i)) for i in range(9)]]:
            yield 'order', (tasks,)


def queue():
    rng = random.Random(12)
    for deps in graphs():
        for _ in range(6):
            done = {i:None for i in deps if rng.randrange(3)==0}
            busy = {i for i in deps if rng.randrange(4)==0}
            yield '_next_ready', (deps,done,busy)
    for deps in [{2:[],1:[]},{}, {0:()}, {1:(4,)}, {8:()}, {True:()},
                 {i:[] for i in range(1,10)}, {1:None}]:
        yield '_next_ready', (deps,{},set())


def result(module, method, args):
    try:
        value = getattr(module,method)(*args)
        return type(value),repr(value)
    except Exception as err:
        return type(err),str(err)


def inconsistent_masks(root):
    """A stale or malformed packed native answer must never unblock an unsafe lane."""
    import native_metrics
    scenarios = [
        ({1:(2,),2:()}, {}, set(), 17, 2),
        ({2:(),1:()}, {}, set(), 34, 1),
        ({1:(),2:()}, {}, {1}, 17, 2),
        ({1:(),2:()}, {1:None}, set(), 17, 2),
        ({1:(2,),2:(1,)}, {}, set(), 49, None),
        ({1:(),2:()}, {}, set(), 0, 1),
        ({1:(),2:()}, {}, set(), 67, 1),
    ]
    for deps,done,busy,packed,expected in scenarios:
        with patch.object(native_metrics,'call',return_value=packed) as spy:
            queue_module = load(root,'ready_queue')
            assert queue_module._next_ready(deps,done,busy) == expected
            spy.assert_called_once()
            assert spy.call_args[0][0] == 'ccc_ready_pick'
    # The first lane is correct even if the second eligible lane is missing.
    # Check that the partial set was rejected, not merely the returned index.
    with patch.object(native_metrics, 'call', return_value=17) as spy:
        queue_module = load(root, 'ready_queue')
        answer = queue_module._native_next_ready({1: (), 2: ()}, {}, set())
        assert answer is queue_module._FALLBACK
        spy.assert_called_once_with('ccc_ready_pick', 2, 0, 0, 0, 0)
    print('PASS invalid queue masks',len(scenarios) + 1)


def level_safety(root, name):
    """Invalid ready sets must not reorder dependencies or hide cycles."""
    import native_metrics
    def calculate(nodes):
        if name == 'assignment':
            return module.order(nodes)
        return module._levels([t['id'] for t in nodes], [t['depends_on'] for t in nodes])

    count = 0
    for mask in (True,0,1,2,3,4,-1,None):
        with patch.object(native_metrics,'call',return_value=mask) as spy:
            module = load(root,name)
            a = dict(id='a',depends_on=['b'])
            b = dict(id='b',depends_on=[])
            assert calculate([a,b]) == [['b'],['a']]
            assert calculate([dict(a,depends_on=[]),b]) == [['a','b']]
            try:
                calculate([a,dict(b,depends_on=['a'])])
            except ValueError:
                pass
            else:
                raise AssertionError("cycle accepted")
            assert spy.called
            count += 3
    print("PASS level safety",name,count)


def compare(current, previous, name, fallback):
    import native_metrics
    import codex_catalog
    counts = Counter()
    bad = []
    original = native_metrics.call

    def observe(symbol,*args):
        counts[symbol] += 1
        if fallback:
            return None
        value = original(symbol,*args)
        if value in (-1,None):
            bad.append((symbol,args,value))
        return value

    cases = profiles(name)
    if name in ('assignment','handoff'):
        cases = topology(name)
    if name == 'ready_queue':
        cases = queue()
    with patch.object(native_metrics,'call',observe), patch.object(
            codex_catalog,'selected',return_value='gpt-6.1-sol') as select:
        before = load(previous,name)
        after = load(current,name)
        for i,(method,args) in enumerate(cases,1):
            select.reset_mock()
            old = result(before,method,args)
            calls = select.call_count
            select.reset_mock()
            new = result(after,method,args)
            if old!=new or calls!=select.call_count:
                raise AssertionError((name,i,args,old,new))
    assert counts and not bad, (name,counts,bad[:1])
    print('PASS',name,'fallback' if fallback else 'native',i,dict(counts))


if __name__ == '__main__':
    new_dir,old_dir = [Path(p).resolve() for p in sys.argv[1:3]]
    sys.path[:0] = [str(new_dir),str(new_dir.parent)]
    for fallback in (False,True):
        compare(new_dir,old_dir,sys.argv[3],fallback)
    if sys.argv[3] == 'ready_queue':
        inconsistent_masks(new_dir)
    if sys.argv[3] in ('assignment','handoff'):
        level_safety(new_dir,sys.argv[3])
