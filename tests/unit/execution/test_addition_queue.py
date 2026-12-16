from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
import os
import select
from unittest.mock import patch

import addition_queue as queue
from queue_policy import decision
from queue_events import watch
from combined_checks import verify


class AdmissionTests(TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.parent = Path(work.name)

    def test_capacity_and_order(self):
        for active in range(3):
            for capacity in (1, 2):
                for rank in range(8):
                    expected = 'start' if active < capacity and rank == 0 else 'wait'
                    self.assertEqual(decision(rank, active, capacity, False), expected)
                    self.assertEqual(decision(rank, active, capacity, True), 'stop')
        for invalid in (2.0, None):
            self.assertEqual(decision(invalid, 0, 2, False), 'stop')

    def test_only_rank_zero_starts_with_free_capacity(self):
        self.assertEqual(decision(0, 0, 2, False), "start")
        for rank in range(1, 8):
            with self.subTest(rank=rank):
                self.assertEqual(decision(rank, 0, 2, False), "wait")

    def test_admission_limit(self):
        for capacity in range(1, 3):
            for active in range(3):
                expected = "start" if active < capacity else "wait"
                self.assertEqual(decision(0, active, capacity, False), expected)
        self.assertEqual(decision(0, 0, 2, True), "stop")

    def test_invalid_or_out_of_range_inputs_stop(self):
        cases = (
            (True, 0, 2, False),
            (0, False, 2, False),
            (0, 0, True, False),
            (0, 0, 2, 1),
            (8, 0, 2, False),
            (0, 3, 2, False),
            (0, 0, 0, False),
            (-1, 0, 2, False),
        )
        for args in cases:
            with self.subTest(args=args):
                self.assertEqual(decision(*args), "stop")

    def test_multiple_tasks_reserve_both_slots_until_collection(self):
        plan = dict(tasks=[{}, {}])
        self.assertEqual(queue.can_start(self.parent, plan, False, 0), 'wait')
        (self.parent/'result.json').touch()
        self.assertEqual(queue.can_start(self.parent, plan, False, 0), 'start')
        (self.parent/'STOP').touch()
        self.assertEqual(queue.can_start(self.parent, plan, False, 0), 'stop')

    def test_compatibility_and_invalid_records(self):
        (self.parent/'extensions.json').write_text('2')
        self.assertEqual(queue.index(self.parent), (2, []))
        for count, pending in [(0,['bad']), (True,[]), (8,['a'*64]), (0,['b'*64]*2)]:
            queue.store(self.parent, count, pending)
            with self.assertRaises(ValueError):
                queue.index(self.parent)

    def test_waiter_blocks_clear_even_before_first_child(self):
        queue.store(self.parent, 0, ['a'*64])
        with self.assertRaisesRegex(ValueError, 'queued additions'):
            verify(self.parent, 'head')

    @skipUnless(hasattr(select, 'kqueue'), 'requires macOS directory events')
    def test_close_on_setup_or_body_failure(self):
        for paths in ([self.parent], [self.parent, self.parent/'absent']):
            with patch('queue_events.os.close', wraps=os.close) as close:
                with self.assertRaises(OSError):
                    with watch(paths):
                        raise OSError('body')
                close.assert_called_once()
