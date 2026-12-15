import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
from call_cost import accumulate, estimate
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
