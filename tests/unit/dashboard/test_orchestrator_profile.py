import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace

from orchestrator_profile import current
from pulse import wire, initialize


class ProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        thread = '00000000-0000-7000-8000-000000000001'
        env = patch.dict(os.environ, CODEX_HOME=tmp.name, CODEX_THREAD_ID=thread)
        env.start()
        self.addCleanup(env.stop)
        self.path = Path(tmp.name)/'sessions/2026/01/02'/f'rollout-date-{thread}.jsonl'
        self.path.parent.mkdir(parents=True)

    def turn(self, model, effort):
        with self.path.open('a') as f:
            print(json.dumps(dict(type='turn_context',payload=dict(model=model,effort=effort))),file=f)

    def test_latest_for_this_thread_only(self):
        self.turn('gpt-6.1-sol','high')
        self.turn('gpt-6.3-astra','medium')
        self.assertEqual(current(), ['gpt-6.3-astra','medium'])
        with patch.dict(os.environ, CODEX_THREAD_ID='*'):
            self.assertIsNone(current())
        self.turn('private','secret')
        self.assertIsNone(current())

    def test_ambiguous_and_symlink(self):
        self.turn('gpt-6.1-sol','high')
        other = self.path.with_name(self.path.name.replace('date','other'))
        other.write_bytes(self.path.read_bytes())
        self.assertIsNone(current())
        self.path.unlink()
        target = other.rename(other.parent/'target')
        other.symlink_to(target)
        self.assertIsNone(current())

    def test_refresh_turn_without_mutating_history_and_old_server(self):
        self.turn('gpt-6.3-astra','medium')
        live = SimpleNamespace(socket=None,data={},_encode=lambda:b'')
        initialize(live, {}, {'mode':'research'})
        self.turn('gpt-6.1-sol','high')
        previous = dict(live.data)
        initialize(live, previous, {'mode':'research'})
        self.assertEqual(previous['pulse']['orchestrator'],['gpt-6.3-astra','medium'])
        pulse = live.data['pulse']
        pulse['reuse'] = 1
        with patch.dict(sys.modules,cgo_live=SimpleNamespace(MAX_BYTES=1024)):
            for level in (3,4,5):
                live.supports_pulse = level
                with wire(live):
                    self.assertEqual('reuse' in live.data['pulse'],level>=4)
                    self.assertEqual('orchestrator' in live.data['pulse'],level==5)
                self.assertEqual(pulse['orchestrator'],['gpt-6.1-sol','high'])

    def test_display_briefs_only_on_compatible_viewer(self):
        pulse = dict(briefs=['test coverage'], audit='pass')
        live = SimpleNamespace(data=dict(pulse=pulse),_encode=lambda:b'frame')
        with patch.dict(sys.modules, cgo_live=SimpleNamespace(MAX_BYTES=2048)):
            for level, capable in [(4,False), (5,False), (6,False), (6,True)]:
                live.supports_pulse, live.supports_briefs = level, capable
                with wire(live):
                    self.assertEqual('briefs' in live.data['pulse'], capable)
                self.assertIs(live.data['pulse'], pulse)
            live._encode = lambda: bytes(8193)
            with wire(live):
                self.assertNotIn('briefs',live.data['pulse'])
            self.assertIs(live.data['pulse'], pulse)

    def test_size_pressure_keeps_original_statistics(self):
        data = dict(pulse=dict(orchestrator=['gpt-6.3-astra','medium'],reuse=1))
        live = SimpleNamespace(data=data,supports_pulse=5,_encode=lambda:json.dumps(data))
        with patch.dict(sys.modules,cgo_live=SimpleNamespace(MAX_BYTES=40)):
            with wire(live):
                self.assertEqual(data['pulse'], {'reuse':1})
        self.assertIn('orchestrator', data['pulse'])
