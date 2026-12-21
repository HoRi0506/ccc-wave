"""Race reviewed withdrawals against real queue files, leases and the directory lock."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from unittest.mock import patch

from addition_queue import index, store
from completion import locked
from plan import digest, load, save
from queue_cleanup import cleanup
from queue_lease import lease


class CleanupRaceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.parent = Path(directory.name).resolve()
        self.snap = dict(plan={}, scope=dict(session='test'))
        self.head = digest(self.snap)
        save(self.parent/'plan.json', self.snap)
        save(self.parent/'reserved.json', self.head)
        self.pending = ['a' * 64, 'b' * 64]
        store(self.parent, 0, self.pending)
        for key in self.pending:
            with lease(self.parent, key, self.head, [], False):
                pass
        self.binding = self.start(patch('queue_cleanup.binding', return_value=self.snap['scope']))
        self.publish = self.start(patch('queue_cleanup.publish'))
        self.before = index(self.parent)
        self.assertEqual(self.before[1], self.pending)

    def start(self, patcher):
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def generations(self):
        return [load(self.parent/('.queue-' + key)/'registration.json')['generation']
                for key in self.pending]

    def preview(self):
        result = cleanup(self.parent)
        self.assertEqual(result, dict(state='preview', positions=[1, 2],
                                      sha256=result['sha256'], waiting=2))
        return result['sha256']

    def assert_untouched(self):
        self.assertEqual(index(self.parent), self.before)
        self.publish.assert_not_called()

    def test_generation_change_under_lock_rejects_reviewed_withdrawal(self):
        stale = self.preview()
        original = self.generations()
        held, attempting = Event(), Event()

        def renew():
            try:
                with locked(self.parent):
                    held.set()
                    attempting.wait()
                    with lease(self.parent, self.pending[0], self.head, self.pending, True):
                        pass
            finally:
                # Release the peer even when the lock itself could not be taken.
                held.set()

        def withdraw():
            held.wait()
            attempting.set()
            return cleanup(self.parent, stale)

        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                renewal = pool.submit(renew)
                withdrawal = pool.submit(withdraw)
                # Surface a renewal failure before judging the withdrawal.
                renewal.result()
                with self.assertRaisesRegex(ValueError, 'queue changed'):
                    withdrawal.result()
            finally:
                held.set()
                attempting.set()

        renewed = self.generations()
        self.assertNotEqual(renewed[0], original[0])
        self.assertEqual(renewed[1], original[1])
        self.assert_untouched()

        fresh = self.preview()
        self.assertNotEqual(fresh, stale)
        with self.assertRaisesRegex(ValueError, 'queue changed'):
            cleanup(self.parent, stale)
        self.assert_untouched()
        self.assertEqual(cleanup(self.parent, fresh),
                         dict(state='withdrawn', positions=[1, 2], waiting=0))
        self.assertEqual(index(self.parent), (self.before[0], []))
        self.publish.assert_called_once_with(self.parent, [])

    def test_same_sha_withdrawals_have_exactly_one_winner(self):
        sha = self.preview()
        evidence = self.generations()
        barrier = Barrier(2)

        def withdraw():
            barrier.wait()
            try:
                return cleanup(self.parent, sha)
            except ValueError as error:
                # Expected for the loser only; the outcomes are asserted below.
                return error

        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                futures = [pool.submit(withdraw) for _ in range(2)]
                outcomes = [future.result() for future in futures]
            finally:
                # Wake a lone waiter if its peer never started.
                barrier.abort()

        winners = [item for item in outcomes if not isinstance(item, ValueError)]
        losers = [item for item in outcomes if isinstance(item, ValueError)]
        self.assertEqual(winners, [dict(state='withdrawn', positions=[1, 2], waiting=0)])
        self.assertEqual(len(losers), 1)
        self.assertIn('queue changed', str(losers[0]))
        self.publish.assert_called_once_with(self.parent, [])
        self.assertEqual(index(self.parent), (self.before[0], []))
        # Withdrawal edits the list only and keeps the execution evidence.
        self.assertEqual(self.generations(), evidence)

    def test_session_mismatch_rejects_preview_and_withdrawal(self):
        sha = self.preview()
        self.binding.return_value = dict(session='other')
        for expected in (None, sha):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, 'queue scope changed'):
                    cleanup(self.parent, expected)
                self.assert_untouched()
        self.binding.return_value = self.snap['scope']
        self.assertEqual(self.preview(), sha)


if __name__ == '__main__':
    unittest.main()
