import unittest
from queue_recovery import classify
class Recovery(unittest.TestCase):
    def test_states(self):
        self.assertEqual(classify(True,False,False,True),'recoverable')
        self.assertEqual(classify(True,True,False,True),'waiting')
        self.assertEqual(classify(False,False,False,True),'removed')
        self.assertEqual(classify(True,False,True,True),'admitted')
    def test_guard(self):
        for args in [(True,False,False,False), (True,0,False,True),([],True,True,True)]:
            self.assertEqual(classify(*args),'hold')


class GenerationTests(unittest.TestCase):
    def test_withdraw_and_requeue_invalidates_old_supervisor(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from queue_lease import lease, state

        with TemporaryDirectory() as folder:
            root = Path(folder)
            ticket = 'a'*64
            pending = [ticket]
            old, fresh = '1'*32, '2'*32
            with lease(root, ticket, 'head', [], False, old):
                self.assertEqual(state(root, ticket, 'head', pending), 'waiting')
            self.assertEqual(state(root, ticket, 'head', pending), 'recoverable')
            self.assertEqual(state(root, ticket, 'other', pending), 'hold')
            with lease(root, ticket, 'head', [], False, fresh):
                pass
            with self.assertRaises(ValueError):
                lease(root, ticket, 'head', pending, True, old)
            with lease(root, ticket, 'head', pending, True, fresh):
                pass
            with self.assertRaises(ValueError):
                lease(root, ticket, 'head', pending, True, fresh)


class WatchTests(unittest.TestCase):
    def test_only_matching_orphan_is_eligible(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from queue_watch import recoverable
        from queue_lease import lease
        key, generation = 'b'*64, 'a'*32
        with TemporaryDirectory() as tmp:
            parent = Path(tmp)
            with lease(parent, key, 'head', [], False, generation):
                pass
            with patch('queue_lease.overview') as report:
                for status in ('waiting', 'admitted', 'hold', 'recoverable'):
                    report.return_value = dict(waiting=[key], queue_states=[status])
                    self.assertFalse(recoverable(parent, 'c'*32))
                    self.assertEqual(recoverable(parent, generation), status == 'recoverable')
                report.return_value = dict(waiting=[], queue_states=[])
                self.assertFalse(recoverable(parent, generation))

    def test_ordinary_exit_and_cancel_do_not_dispatch_again(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from queue_watch import supervise
        with patch.dict(sys.modules, ccc_preview=SimpleNamespace(__file__=__file__)), \
                patch('controller.private'), patch('controller.dispatch') as dispatch, \
                patch('queue_watch.subprocess.Popen') as launch:
            owner = launch.return_value.__enter__.return_value
            owner.pid = 42
            for status in [0, 1, -2, -15]:
                owner.wait.return_value = status
                self.assertEqual(supervise(['plan','table','sha','parent']),
                                 status if status >= 0 else 128-status)
            owner.wait.return_value = -9
            with patch('queue_watch.recoverable', return_value=False):
                with self.assertRaises(ValueError):
                    supervise(['plan','table','sha','parent'])
            dispatch.assert_not_called()
