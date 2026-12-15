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
