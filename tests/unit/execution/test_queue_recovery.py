import unittest
import queue_recovery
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


class NativeRecoveryTests(unittest.TestCase):
    STATES = ('hold', 'admitted', 'removed', 'waiting', 'recoverable')
    # (pending, owned, admitted, matches, native code)
    CASES = (
        (0, 0, 0, 0, 0), (0, 0, 0, 1, 2), (0, 0, 1, 0, 0), (0, 0, 1, 1, 1),
        (0, 1, 0, 0, 0), (0, 1, 0, 1, 2), (0, 1, 1, 0, 0), (0, 1, 1, 1, 1),
        (1, 0, 0, 0, 0), (1, 0, 0, 1, 4), (1, 0, 1, 0, 0), (1, 0, 1, 1, 1),
        (1, 1, 0, 0, 0), (1, 1, 0, 1, 3), (1, 1, 1, 0, 0), (1, 1, 1, 1, 1),
    )

    def check_all(self, module=queue_recovery):
        for *flags, code in self.CASES:
            with self.subTest(flags=flags):
                self.assertEqual(module.classify(*map(bool, flags)), self.STATES[code])

    def test_all_combinations_call_native_once_in_order(self):
        from unittest.mock import patch
        self.assertEqual(len({case[:4] for case in self.CASES}), 16)
        for *flags, code in self.CASES:
            with self.subTest(flags=flags), \
                    patch.object(queue_recovery, '_native_call', return_value=code) as native:
                self.assertEqual(classify(*map(bool, flags)), self.STATES[code])
                native.assert_called_once_with('ccc_queue_recovery', *flags)
                self.assertTrue(all(type(arg) is int for arg in native.call_args[0][1:]))

    def test_native_state_maps_every_code(self):
        from unittest.mock import patch
        for code, state in enumerate(self.STATES):
            with patch.object(queue_recovery, '_native_call', return_value=code):
                self.assertEqual(
                    queue_recovery._native_state(True, False, False, True), state)

    def test_wrong_valid_codes_never_override_python(self):
        from unittest.mock import patch
        for code in range(len(self.STATES)):
            with patch.object(queue_recovery, '_native_call', return_value=code):
                self.check_all()

    def test_expected_states_are_complete_and_immutable(self):
        expected = {tuple(map(bool, flags)): self.STATES[code]
                    for *flags, code in self.CASES}
        self.assertEqual(dict(queue_recovery._EXPECTED_STATES), expected)
        self.assertTrue(all(type(flag) is bool
                            for key in queue_recovery._EXPECTED_STATES for flag in key))
        with self.assertRaises(TypeError):
            queue_recovery._EXPECTED_STATES[(False, False, False, False)] = 'admitted'

    def test_repeated_calls_do_not_reexecute_decide(self):
        from unittest.mock import patch
        with patch.object(queue_recovery, '_decide',
                          side_effect=AssertionError('runtime decision')) as decide, \
                patch.object(queue_recovery, '_native_call', return_value=None) as native:
            for _ in range(256):
                self.check_all()
            decide.assert_not_called()
            self.assertEqual(native.call_count, 4096)

    def test_wrong_then_correct_response_calls_native_each_time(self):
        from unittest.mock import call, patch
        for *flags, code in self.CASES:
            args = tuple(map(bool, flags))
            wrong = (code + 1) % len(self.STATES)
            with self.subTest(flags=flags), \
                    patch.object(queue_recovery, '_native_call',
                                 side_effect=[wrong, code]) as native:
                self.assertEqual(classify(*args), self.STATES[code])
                self.assertEqual(classify(*args), self.STATES[code])
                self.assertEqual(native.mock_calls, [
                    call('ccc_queue_recovery', *flags),
                    call('ccc_queue_recovery', *flags),
                ])

    def test_invalid_results_fall_back(self):
        from unittest.mock import patch

        class IntChild(int):
            pass

        for result in (None, True, False, 1.0, '1', [], IntChild(1), -1, 5, 2**63):
            with self.subTest(result=result), \
                    patch.object(queue_recovery, '_native_call', return_value=result):
                self.assertIsNone(queue_recovery._native_state(True, False, True, True))
                self.check_all()

    def test_native_exceptions_fall_back(self):
        from unittest.mock import patch
        for error in (OSError, RuntimeError, TypeError, ValueError):
            with self.subTest(error=error), \
                    patch.object(queue_recovery, '_native_call', side_effect=error):
                self.check_all()

    def test_missing_adapter_falls_back(self):
        from unittest.mock import patch
        with patch.object(queue_recovery, '_native_call', None):
            self.check_all()

    def test_import_failure_is_safe(self):
        import sys
        from importlib.util import module_from_spec, spec_from_file_location
        from unittest.mock import patch

        class Broken:
            @property
            def call(self):
                raise RuntimeError('broken adapter')

        for adapter in (None, Broken()):
            with self.subTest(adapter=adapter), \
                    patch.dict(sys.modules, {'native_metrics': adapter}):
                spec = spec_from_file_location('queue_recovery_isolated',
                                               queue_recovery.__file__)
                module = module_from_spec(spec)
                spec.loader.exec_module(module)
                self.assertIsNone(module._native_call)
                self.check_all(module)

    def test_non_bool_holds_without_native_call(self):
        from unittest.mock import patch
        with patch.object(queue_recovery, '_native_call', return_value=4) as native:
            for *flags, _ in self.CASES:
                for position in range(4):
                    for invalid in (0, 1, 1.0, None, 'x', []):
                        args = [bool(flag) for flag in flags]
                        args[position] = invalid
                        with self.subTest(args=args):
                            self.assertEqual(classify(*args), 'hold')
            native.assert_not_called()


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
