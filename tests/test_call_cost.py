import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
from call_cost import accumulate, cache_saving, estimate
from pulse import wire


class CostProjection(TestCase):
    def test_unknown_not_free(self):
        self.assertIsNone(estimate({},dict(input=12,cached=2,output=1)))
        self.assertIsNone(estimate(dict(provider='claude',model='claude-opus-5-5'),
                                   dict(input=12,cached=2,output=1)))

    def test_out_of_order_completion_and_repair(self):
        rows = [['work',1,0],['work',2,0],['review',2,0],['work',2,1]]
        frame = dict(rows=rows,pulse={})
        for index,amount in [(1,12),(0,10),(1,4),(3,35),(2,None),(2,100)]:
            accumulate(frame,tuple(rows[index]),amount)
        self.assertEqual(frame['pulse']['costs'],[10,16,-1,35])

    def test_capability_and_size_fallback(self):
        pulse = dict(costs=[1800],usage=[1,1,1])
        live = SimpleNamespace(data=dict(pulse=pulse),_encode=lambda:b'frame')
        with patch.dict(sys.modules,cgo_live=SimpleNamespace(MAX_BYTES=2048)):
            for level,supported in [(4,False),(5,False),(6,False),(6,True)]:
                live.supports_pulse,live.supports_costs = level,supported
                with wire(live):
                    self.assertEqual('costs' in live.data['pulse'],supported)
                self.assertIs(live.data['pulse'],pulse)
            live._encode = lambda: bytes(8193)
            with wire(live):
                self.assertNotIn('costs',live.data['pulse'])
            self.assertEqual(pulse['costs'],[1800])

    def test_previous_revision_totals(self):
        from call_cost import previous_total
        f=dict(revision=1,calls=2,pulse=dict(costs=[100,None,20]))
        self.assertEqual(previous_total(f),120)
        f['revision']=2
        self.assertEqual(previous_total(f),-1)
        f['pulse']['prior_cost']=15
        self.assertEqual(previous_total(f),135)
        f['calls']=3
        self.assertEqual(previous_total(f),-1)
        f['pulse']['measured_cost_calls']=3
        self.assertEqual(previous_total(f),135)
        f['pulse']['costs'][2]=-1
        self.assertEqual(previous_total(f),-1)

    def test_compatible_projection(self):
        pulse=dict(costs=[10],targets=[[10,40,1]],prior_cost=20,measured_cost_calls=1)
        live=SimpleNamespace(data=dict(pulse=pulse),supports_pulse=6,_encode=lambda:b'frame')
        with patch.dict(sys.modules,cgo_live=SimpleNamespace(MAX_BYTES=8192)):
            with wire(live):
                self.assertEqual(live.data['pulse'],dict(targets=[[10,20,1]]))
            live.supports_prior=live.supports_target_names=True
            with wire(live):
                self.assertEqual(live.data['pulse'],dict(targets=[[10,40,1]],prior_cost=20))
            self.assertIs(live.data['pulse'],pulse)

    def test_prior_cost_bound_to_same_request_and_immediate_revision(self):
        from tempfile import TemporaryDirectory
        from call_cost import prior_cost
        from plan import save
        with TemporaryDirectory() as tmp:
            history=Path(tmp)
            current=dict(id='abc',session='xyz',revision=2)
            save(history/'frame.json',dict(current,revision=1,calls=1,pulse=dict(costs=[123])))
            self.assertEqual(prior_cost(history,current),123)
            for key,value in [('id','other'),('session','other'),('revision',3)]:
                self.assertEqual(prior_cost(history,{**current,key:value}),-1)


SOL = dict(provider='codex',model='gpt-6.1-sol')
OPUS = dict(provider='claude',model='claude-opus-5-5')


class NoCopy(dict):
    def copy(self):
        raise AssertionError('copied')


class Opaque:
    def get(self,*args):
        raise AssertionError('field access')

    def copy(self):
        raise AssertionError('copied')

    def __getitem__(self,key):
        raise AssertionError('field access')


class CacheSaving(TestCase):
    def check(self,role,usage,expected):
        role_before,usage_before = deepcopy(role),deepcopy(usage)
        result = cache_saving(role,usage)
        if expected is None:
            self.assertIsNone(result)
        else:
            self.assertIs(type(result),int)
            self.assertEqual(result,expected)
        self.assertEqual(role,role_before)
        self.assertEqual(usage,usage_before)
        self.assertEqual(type(usage),type(usage_before))

    def test_sol_normal(self):
        for cached in (0,1,400,1000):
            for output in (0,10,999):
                self.check(SOL,dict(input=1000,cached=cached,output=output),19*cached)
        self.check(SOL,dict(input=272000,cached=500,output=3),19*500)

    def test_sol_long(self):
        self.check(SOL,dict(input=272001,cached=500,output=3),38*500)
        self.check(SOL,dict(input=300000,cached=1000,output=7),38000)
        self.check(SOL,dict(input=300000,cached=0,output=7),0)

    def test_sol_writes_ignored(self):
        self.check(SOL,dict(input=1000,cached=400,output=5,cache_write=300),7600)
        self.check(SOL,dict(input=1000,cached=400,output=5,cache_write=0),7600)

    def test_sol_extra_keys_ignored(self):
        self.check(SOL,dict(input=1000,cached=10,output=5,note='x'),190)

    def test_opus_reads_and_writes(self):
        self.check(OPUS,dict(input=1000,cached=400,output=10,cache_write=100),38*400-10*100)
        self.check(OPUS,dict(input=1000,cached=400,output=10,cache_write=0),15200)
        self.check(OPUS,dict(input=1000,cached=400,output=500,cache_write=0),15200)
        self.check(OPUS,dict(input=1000,cached=0,output=10,cache_write=0),0)

    def test_opus_negative_savings(self):
        self.check(OPUS,dict(input=1000,cached=0,output=10,cache_write=100),-1000)
        self.check(OPUS,dict(input=1000,cached=10,output=10,cache_write=100),380-1000)

    def test_non_dict_role_or_usage(self):
        usage = dict(input=1000,cached=400,output=10,cache_write=0)
        before = deepcopy(usage)
        for bad in (None,[],[1],(),3,0,1.5,'x',Opaque()):
            self.assertIsNone(cache_saving(bad,usage))
            self.assertIsNone(cache_saving(SOL,bad))
            self.assertIsNone(cache_saving(OPUS,bad))
            self.assertIsNone(cache_saving(bad,bad))
        self.assertEqual(usage,before)
        self.assertEqual(SOL,dict(provider='codex',model='gpt-6.1-sol'))
        self.assertEqual(OPUS,dict(provider='claude',model='claude-opus-5-5'))

    def test_unknown_role(self):
        usage = dict(input=1000,cached=400,output=10,cache_write=0)
        for role in ({},dict(provider='codex'),dict(provider='claude',model='other'),
                     dict(provider='codex',model='claude-opus-5-5'),
                     dict(provider='claude',model='gpt-6.1-sol')):
            self.check(role,usage,None)

    def test_unknown_usage(self):
        for role in (SOL,OPUS):
            for usage in ({},dict(cached=1,output=1,cache_write=0),
                          dict(input=None,cached=0,output=1,cache_write=0)):
                self.check(role,usage,None)

    def test_no_copy_when_estimate_unknown(self):
        self.assertIsNone(cache_saving(dict(provider='x'),NoCopy(input=10,cached=1,output=1)))
        self.assertIsNone(cache_saving(SOL,NoCopy(cached=0,output=1)))
        self.assertIsNone(cache_saving(OPUS,NoCopy(cached=0,output=1,cache_write=0)))

    def test_inputs_not_mutated(self):
        role = dict(SOL,extra=[1])
        usage = dict(input=300000,cached=1000,output=7,cache_write=5,extra=[2])
        extra = usage['extra']
        self.check(role,usage,38000)
        self.assertIs(usage['extra'],extra)
        usage = dict(input=1000,cached=400,output=10,cache_write=100)
        self.check(OPUS,usage,14200)
        self.assertEqual(cache_saving(OPUS,usage),14200)
