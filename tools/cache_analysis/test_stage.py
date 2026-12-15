import unittest
from cache_report import by_stage,by_provider

class Stage(unittest.TestCase):
    def test_groups(self):
        a=dict(stage='plan',provider='claude',usage=dict(input=10,cached=6,output=1))
        b=dict(stage='work',provider='codex')
        c=dict(a,provider='codex')
        self.assertEqual(by_stage(iter([a,b,c,a])),{'plan':by_provider([a,c,a]),'work':by_provider([b])})
        self.assertEqual(by_stage([]),{})
