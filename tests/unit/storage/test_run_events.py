import json
from pathlib import Path
import select
import tempfile
import unittest
from unittest.mock import patch

import run_events


class Events(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.rows = [['work',1,0,'running','sol','high'],['work',2,0,'pending','opus','medium']]
        from plan import save
        from session_scope import binding
        plan = dict(mode='research')
        save(self.folder/'plan.json', dict(plan=plan, scope=binding(plan, self.folder)))
        self.publish(1)

    def publish(self,seq):
        path = self.folder/'new'
        path.write_text(json.dumps(dict(seq=seq,revision=1,rows=self.rows)))
        path.replace(self.folder/'frame.json')

    def test_attempt(self):
        self.rows += [['review',1,0,'revise','opus','high'],['work',1,1,'failed','sol','high']]
        self.publish(3)
        data = run_events.snapshot(self.folder)
        self.assertEqual([i['status'] for i in data['lanes']],['failed','pending'])

    @unittest.skipUnless(hasattr(select,'kqueue'),'requires kqueue')
    def test_replacement_between_read_and_wait(self):
        read = run_events.snapshot
        def race(folder):
            current = read(folder)
            if current['seq']==1:
                self.rows[0][3]='verified'
                self.publish(2)
            return current
        with patch.object(run_events,'snapshot',race):
            self.assertEqual(run_events.change(self.folder,1)['seq'],2)
        self.assertEqual(run_events.change(self.folder,0)['seq'],2)
        self.rows.append(['result',0,0,'anchor','none','none'])
        self.publish(3)
        held = run_events.change(self.folder,3)
        self.assertEqual(held['result'],'anchor')
        self.assertEqual(held['lanes'][1]['outcome'],'held')
        with self.assertRaises(ValueError):
            run_events.change(self.folder,4)

    @unittest.skipUnless(hasattr(select, 'kqueue'), 'requires kqueue')
    def test_idle_is_not_success(self):
        state = run_events.await_runner(self.folder)
        self.assertEqual(state['runner'], 'idle')
        self.assertIsNone(state['result'])

    @unittest.skipUnless(hasattr(select, 'kqueue'), 'requires kqueue')
    def test_normal_exit_without_frame_change(self):
        import os
        from runner_lock import exclusive
        original = run_events.snapshot
        marker = self.folder/'runner.json'
        with exclusive(self.folder):
            marker.write_text(json.dumps(dict(pid=os.getpid())))
            def stop_after_read(folder):
                state = original(folder)
                if marker.exists():
                    self.assertEqual(state['runner'], 'running')
                    marker.unlink()
                return state
            with patch.object(run_events, 'snapshot', stop_after_read):
                state = run_events.await_runner(self.folder)
        self.assertEqual(state['runner'], 'idle')
        self.assertEqual(state['seq'], 1)

    @unittest.skipUnless(hasattr(select, 'kqueue'), 'requires kqueue')
    def test_interrupted_is_not_idle(self):
        import os
        (self.folder/'runner.json').write_text(json.dumps(dict(pid=os.getpid())))
        state = run_events.await_runner(self.folder)
        self.assertEqual((state['runner'], state['result']), ('interrupted', 'anchor'))
