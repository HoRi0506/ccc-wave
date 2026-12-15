"""The live path must retain plan validation and reviewed-only handoff."""
import sys
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'wave'))
from dependencies import dispatch
from plan import digest


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.peers = SimpleNamespace(cancel=Event())
        self.tasks = [{'id': 'b'}, {'id': 'a'}]
        nodes = [dict(id='b', depends_on=['a']), dict(id='a', depends_on=[])]
        self.table = dict(nodes=nodes, groups=[['a'], ['b']])
        self.record = dict(draft=dict(table=self.table))

    def test_reversed(self):
        source = {'a.py': 'x = 1'}
        events = []

        def worker(lane, task):
            events.append(lane)
            if lane == 2:
                self.assertNotIn('reviewed_inputs', task)
                return dict(files=source)
            self.assertEqual(task['reviewed_inputs'],
                             {'a':dict(files=source, sha256=digest(source))})
            return dict(files={'b.py':'pass'})

        results = dispatch(self.peers, self.tasks, worker, self.record)
        self.assertEqual(events,[2,1])
        self.assertEqual(results[1],dict(files=source))
        self.assertNotIn('reviewed_inputs', self.tasks[0])

    def test_rejected_predecessor(self):
        calls = []

        def worker(lane, task):
            calls.append(lane)
            raise ValueError('rejected')

        with self.assertRaisesRegex(ValueError, 'rejected'):
            dispatch(self.peers,self.tasks,worker,self.record)
        self.assertEqual(calls,[2])
        self.assertTrue(self.peers.cancel.is_set())

    def test_invalid_groups_before_dispatch(self):
        self.table['groups'] = [['a','b']]
        with self.assertRaises(ValueError):
            dispatch(self.peers,self.tasks,self.fail,self.record)

    def test_no_authority_from_preview(self):
        with self.assertRaises(ValueError):
            dispatch(self.peers,[{}]*3,self.fail,None)

    def test_no_prefetch_on_failure_with_eight_ready(self):
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        import ready_queue

        submitted = []
        peer_started = Event()
        cancel = Event()

        class CountingPool(ThreadPoolExecutor):
            def submit(self, fn, lane, inputs):
                submitted.append(lane)
                return super().submit(fn, lane, inputs)

        def worker(lane, inputs):
            if lane == 1:
                self.assertTrue(peer_started.wait(10))
                raise ValueError('rejected')
            peer_started.set()
            self.assertTrue(cancel.wait(10))

        with patch.object(ready_queue, 'ThreadPoolExecutor', CountingPool):
            with self.assertRaisesRegex(ValueError, 'rejected'):
                ready_queue.run_ready({i: () for i in range(1,9)}, {}, worker, cancel)
        self.assertEqual(submitted, [1,2])
