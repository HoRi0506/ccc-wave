import unittest
from recovery_choice import choose
from resource_summary import summarize


class Observation(unittest.TestCase):
    def test_unique(self):
        self.assertEqual(choose(['done','interrupted']), 1)
        for other in ('active','interrupted','unknown',False,[],None):
            self.assertIsNone(choose(['interrupted',other]))
        self.assertIsNone(choose([]))

    def test_sample(self):
        self.assertEqual(summarize([1048577,2]), [2,2])
        self.assertEqual(summarize([2**53-1,1]), [2**33,1])
        for bad in ([0,1],[1,False],[2**53,1],[2,2**31],None):
            self.assertIsNone(summarize(bad))

    def test_legacy_wire_and_size_pressure(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from pulse import wire
        raw = dict(rss_sample=[511410176,14])
        live = SimpleNamespace(data=dict(pulse=raw), supports_pulse=6)
        with patch.dict(sys.modules,cgo_live=SimpleNamespace(MAX_BYTES=8192)):
            for enabled, size in [(False, 1),(True, 8193),(True, 500)]:
                live.supports_memory = enabled
                live._encode = lambda: bytes(size)
                with wire(live):
                    self.assertNotIn('rss_sample', live.data['pulse'])
                    self.assertEqual(live.data['pulse'].get('memory'),
                                     [488,14] if enabled and size < 8192 else None)
                self.assertIs(live.data['pulse'], raw)

    def test_reentry_and_ambiguity(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import session_scope
        from discovery import discover, remember
        from completion import persist
        from plan import digest
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,
                HOME=tmp, CODEX_THREAD_ID='one'), patch.object(
                    session_scope, 'BASE', Path(tmp)/'scopes'):
            home = Path(tmp).resolve()
            root = home/'project'
            root.mkdir()
            plan = dict(root=str(root),mode='code')
            snap = dict(assignment={},plan=plan,scope=session_scope.binding(plan,home))
            def register(name):
                folder = home/name
                folder.mkdir(mode=0o700)
                persist(folder/'plan.json',snap)
                persist(folder/'runner.json',dict(pid=1,phase='go',head=digest(snap)))
                return remember(folder,snap)
            entry = register('a')
            self.assertEqual(discover(root)['state'],'found')
            self.assertEqual(discover(home)['state'],'empty')
            with patch.dict(os.environ,CODEX_THREAD_ID='two'):
                self.assertEqual(discover(root)['state'],'empty')
            register('b')
            self.assertIsNone(discover(root)['selected'])
            entry.unlink()
            entry.symlink_to(home/'a'/'plan.json')
            report = discover(root)
            self.assertIsNone(report['selected'])
            self.assertIn(dict(state='unknown'),report['candidates'])
