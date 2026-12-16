import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from addition_queue import store, waiting
from plan import digest, save
from queue_cleanup import cleanup
from queue_lease import lease


class CleanupTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        snap = dict(plan={}, scope=dict(session='test'))
        self.head = digest(snap)
        save(self.root/'plan.json', snap)
        save(self.root/'reserved.json', self.head)
        self.a, self.b = 'a'*64, 'b'*64
        self.pending = [self.a, self.b]
        store(self.root, 0, self.pending)
        binding = patch('queue_cleanup.binding', return_value=snap['scope'])
        self.binding = binding.start()
        self.addCleanup(binding.stop)
        for key in self.pending:
            with lease(self.root, key, self.head, [], False):
                pass

    def test_preview_and_keep_live_owner(self):
        with lease(self.root, self.b, self.head, self.pending, True):
            preview = cleanup(self.root)
            self.assertEqual(preview['positions'], [1])
            self.assertEqual(waiting(self.root), self.pending)
            cleanup(self.root, preview['sha256'])
            self.assertEqual(waiting(self.root), [self.b])
            self.assertTrue((self.root/('.queue-'+self.a)/'head.json').is_file())
            with self.assertRaises(ValueError):
                cleanup(self.root, preview['sha256'])

    def test_stale_preview_order_scope_and_recovery(self):
        token = cleanup(self.root)['sha256']
        store(self.root, 0, self.pending[::-1])
        with self.assertRaises(ValueError):
            cleanup(self.root, token)
        store(self.root, 0, self.pending)
        with lease(self.root, self.a, self.head, self.pending, True):
            pass
        with self.assertRaises(ValueError):
            cleanup(self.root, token)
        self.binding.return_value = dict(session='other')
        with self.assertRaises(ValueError):
            cleanup(self.root)
        self.assertEqual(waiting(self.root), self.pending)

    def test_admitted_branch_blocks_automatic_handoff(self):
        from recovery import addition_hold
        store(self.root, 1, [self.b])
        self.assertEqual(addition_hold(self.root), dict(
            admitted=1, queued=1, next_action='collect_additions'))
        self.assertEqual(waiting(self.root), [self.b])
        store(self.root, 1, [])
        self.assertEqual(addition_hold(self.root)['next_action'], 'collect_additions')
        store(self.root, 0, [])
        self.assertIsNone(addition_hold(self.root))

    def test_watch_and_admitted_excluded(self):
        with patch('queue_lease.os.getppid', return_value=os.getpid()):
            with lease(self.root, self.a, self.head, [], False, '1'*32):
                pass
        save(self.root/('.queue-'+self.b)/'admitted.json', 'addition-1')
        self.assertEqual(cleanup(self.root)['positions'], [])
        with self.assertRaises(ValueError):
            cleanup(self.root, cleanup(self.root)['sha256'])
