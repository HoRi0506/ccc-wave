"""Compare two installed scripts/wave directories. Run one isolated module at a time."""
from collections import Counter
from contextlib import ExitStack
from importlib.util import spec_from_file_location, module_from_spec
from itertools import product
from pathlib import Path
import json
import ctypes
import shutil
import random
import sys
import tempfile
from unittest.mock import patch


def load(folder, name):
    spec = spec_from_file_location("parity_" + name, folder / (name + ".py"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Comparison:
    def __init__(self, folder, original, name):
        self.before = load(original, name)
        self.after = load(folder, name)
        self.cases = 0

    def compare(self, method, *args):
        expected = getattr(self.before, method)(*args)
        actual = getattr(self.after, method)(*args)
        if json.dumps(expected, sort_keys=True) != json.dumps(actual, sort_keys=True):
            raise AssertionError((method, args, expected, actual))
        if type(expected) is not type(actual):
            raise AssertionError((method, 'type mismatch', expected, actual))
        self.cases += 1

    def agent_cost(self):
        roles = [dict(provider=p, model=m) for p,m in self.before.PRICES]
        for role in roles:
            for total, stored, hour in product([0,1,272000,272001,10**9,10**9+1],
                                               [0,1,True,None,10**9], [0,1,None]):
                self.compare('estimate',role,dict(input=total,cached=0,output=1,
                                                cache_write=stored,cache_hour=hour))
            for _ in range(1500):
                total = random.randrange(10**9+1)
                hit = random.randrange(total+1)
                written = random.randrange(total-hit+1)
                hour = random.randrange(written+1) if role['provider']=='claude' else 0
                self.compare('estimate', role, dict(input=total, cached=hit,
                             output=random.randrange(10**9+1),cache_write=written,cache_hour=hour))
            for field in ('input','cached','output','cache_write','cache_hour'):
                for value in [False,1.0,None,-1,10**80,'2',{},[],2**64+1]:
                    row=dict(input=10,cached=1,output=2,cache_write=1,cache_hour=0)
                    self.compare('estimate',role,{**row,field:value})
                    del row[field]
                    self.compare('estimate',role,row)
        self.compare('estimate',dict(provider='codex',model='unknown'),dict(input=0))

    @staticmethod
    def rows():
        options = [None, -1, 0, 1, 2, 10, 10**12, 10**12+1, 10**60, '1', True, 0.0]
        for _ in range(2400):
            def number():
                return random.choice(options) if random.random()<0.3 else random.randrange(25)
            yield [dict(input=number(),cached=number(),output=number(),cache_write=number())
                   for _ in range(random.randrange(1,6))]
        for inp in range(1,101):
            for cached in range(inp+1):
                yield [dict(input=inp,cached=cached,output=0,cache_write=0)]
        for n in (10**12 - 1, 10**12, 10**12 + 1):
            yield [dict(input=x,cached=0,output=x,cache_write=x) for x in (n, 1)]
            yield [dict(input=x,cached=x,output=x,cache_write=0) for x in (n, 1)]
        for rows in [[],[{}],[None],[{},'x'],None,False,(),[dict(input=1,cached=0)]]:
            yield rows

    def usage_totals(self):
        for rows in self.rows():
            self.compare('totals',rows)
            prev = random.choice([None,[0,0],[10,8],[1,2],[10**12,10**12],[False,0],[],()])
            self.compare('add_usage',prev,rows[0] if rows else None)

    def cache_writes(self):
        for rows in self.rows():
            self.compare('write_total',rows)

    def cache_diagnosis(self):
        for inp,hit,w in product([0,1,2,False,None,10**12,10**12+1,10**70],
                                 [-1,0,1,True,1.0,10**12],[-2,None,True,0,1,10**12]):
            self.compare('diagnose',dict(input=inp,cached=hit,written=w))
            self.compare('diagnose',dict(input=inp,cached=hit))

    def checks(self):
        import session_scope
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            stack.enter_context(patch.object(session_scope,'allowed'))
            stack.enter_context(patch.object(session_scope,'active',return_value=None))
            for mod in [self.before,self.after]:
                stack.enter_context(patch.object(mod,'stage',return_value={'rust':[]}))
                stack.enter_context(patch.object(mod,'environment',return_value={}))
                stack.enter_context(patch.object(mod,'replace_candidates'))
            for mask in range(1,8):
                rows = [dict(state=s) for bit,s in enumerate(('verified','anchor','sinking'))
                        if mask & (1<<bit)]
                def group(*args,**kwargs):
                    args[4].extend(rows)
                with patch.object(self.before,'check_group',group), patch.object(self.after,'check_group',group):
                    self.compare('run',tmp,[])


def loader(current):
    import native_metrics
    library = current.parents[1] / 'target' / 'ccc-shared'
    source = next(library.glob('libccc_metrics.*'))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        local = root / 'scripts' / 'wave'
        local.mkdir(parents=True)
        shutil.copyfile(current / 'native_metrics.py', local / 'native_metrics.py')
        target = root / 'target' / 'ccc-shared' / source.name
        target.parent.mkdir(parents=True)
        for case in ('missing', 'symlink', 'broken', 'wrong-version', 'missing-symbol'):
            with ExitStack() as stack:
                if case == 'symlink':
                    target.symlink_to(source)
                elif case != 'missing':
                    target.write_bytes(b'not a library')
                if case in ('wrong-version','missing-symbol'):
                    fake = stack.enter_context(patch.object(ctypes, 'CDLL'))
                    fake.return_value.ccc_version.return_value = 2
                    if case == 'missing-symbol':
                        del fake.return_value.ccc_cost
                bridge = load(local, 'native_metrics')
                assert bridge.call('ccc_version') is None, case
                stack.enter_context(patch.dict(sys.modules, native_metrics=bridge))
                estimate = load(current, 'agent_cost').estimate
                assert estimate(dict(provider='codex',model='gpt-6.1-sol'),
                                dict(input=12,cached=6,output=4,cache_write=2)) == 536
                target.unlink(missing_ok=True)
    array = (ctypes.c_int64 * 4)(7,0,0,0)
    assert native_metrics.call('ccc_sum',0,1,array) == 7
    assert native_metrics.call('ccc_sum',0,2,array) == -1
    assert native_metrics.call('ccc_sum',0,1,ctypes.cast(array,ctypes.POINTER(ctypes.c_int64))) == -1
    print('PASS loader')


def main(current, previous, name):
    random.seed(564)
    sys.path[:0] = [str(current), str(current.parent)]
    import native_metrics
    if name == 'loader':
        return loader(current)
    calls = Counter()
    original = native_metrics.call
    functions = native_metrics._load()
    batch = functions.get('ccc_sum_batch') if functions is not None else None

    def tracked(symbol,*args):
        value = original(symbol,*args)
        if value is None:
            raise AssertionError(('native unavailable', symbol))
        calls[symbol] += 1
        return value

    with ExitStack() as stack:
        stack.enter_context(patch.object(native_metrics,'call',tracked))
        if batch is not None:
            def tracked_batch(*args):
                value = batch(*args)
                calls['ccc_sum_batch'] += 1
                return value

            tracked_batch.restype = batch.restype
            tracked_batch.argtypes = batch.argtypes
            stack.enter_context(patch.dict(functions, ccc_sum_batch=tracked_batch))
        comparison = Comparison(current,previous,name)
        getattr(comparison,name)()
    assert calls, 'Python-only result cannot establish native parity'
    print('PASS',name,comparison.cases,dict(calls))


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),sys.argv[3])
