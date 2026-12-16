import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from provider_cache import observe
from pulse import wire

SOL = dict(provider='codex',model='gpt-6.1-sol')
OPUS = dict(provider='claude',model='claude-opus-5-5')


class ProviderCacheTests(TestCase):
    def test_providers_and_unknown_are_separate(self):
        p = {}
        observe(p, SOL, dict(input=10,cached=4,output=3), 0)
        observe(p, OPUS, dict(input=20,cached=0,output=1,cache_write=19), 1)
        observe(p, SOL, dict(input=90,cached=16,output=4), 2)
        self.assertEqual(p['provider_cache'],[[100,20,380],[20,0,-190]])
        observe(p, SOL, None, 3)
        observe(p, SOL, dict(input=10,cached=4,output=3), 4)
        self.assertEqual(p['provider_cache'],[[None]*3,[20,0,-190]])

    def test_resumed_legacy_frame(self):
        p = {}
        observe(p, SOL, dict(input=10,cached=4,output=3), 2)
        self.assertNotIn('provider_cache',p)

    def test_compatibility(self):
        p = dict(provider_cache=[[10,4,76],None],targets=[[10,60,1]])
        live = SimpleNamespace(data=dict(pulse=p),supports_pulse=6,
                               supports_target_names=True,_encode=lambda:b'x')
        with patch.dict(sys.modules,cgo_live=SimpleNamespace(MAX_BYTES=2048)):
            with wire(live):
                self.assertEqual(live.data['pulse'],dict(targets=[[10,20,1]]))
            live.supports_cache=live.extended_targets=True
            with wire(live):
                self.assertEqual(live.data['pulse'],p)
            live._encode=lambda:b'x'*8193
            with wire(live):
                self.assertNotIn('provider_cache',live.data['pulse'])
            self.assertIs(live.data['pulse'],p)

    def test_hour_writes_on_legacy_server(self):
        p = dict(provider_cache=[None,[100,0,-4000]], costs=[8000])
        live = SimpleNamespace(data=dict(pulse=p), supports_pulse=6,
                               supports_cache=True, supports_costs=True, _encode=lambda:b'x')
        with patch.dict(sys.modules,cgo_live=SimpleNamespace(MAX_BYTES=2048)):
            with wire(live):
                self.assertEqual(live.data['pulse']['provider_cache'][1],[100,0,None])
                self.assertEqual(live.data['pulse']['costs'], [8000])
            live.supports_hour = True
            with wire(live):
                self.assertEqual(live.data['pulse']['provider_cache'][1],[100,0,-4000])

    def test_write_counts_and_missing_are_distinct(self):
        p = {}
        observe(p, OPUS, dict(input=10038,cached=0,cache_write=10036),0)
        observe(p, OPUS, dict(input=10038,cached=9670,cache_write=366),1)
        observe(p, SOL, dict(input=100,cached=30,cache_write=None),2)
        self.assertEqual(p['provider_writes'],[None,10402])
        live = SimpleNamespace(data=dict(pulse=p),supports_pulse=6,
                               supports_cache=True,_encode=lambda:b'x')
        with patch.dict(sys.modules,cgo_live=SimpleNamespace(MAX_BYTES=2048)):
            with wire(live):
                self.assertNotIn('provider_writes',live.data['pulse'])
        self.assertEqual(p['provider_writes'],[None,10402])
        observe(p,OPUS,dict(input=1,cached=1,cache_write=1),3)
        observe(p,OPUS,dict(input=1,cached=1,cache_write=0),4)
        self.assertIsNone(p['provider_writes'][1])
