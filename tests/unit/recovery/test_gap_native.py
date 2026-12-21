"""Regression tests for the natively checked carry gap decision."""
import importlib.util
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pending_carry

STEMS = ('work-{}', 'work-{}-repair', 'review-{}', 'review-{}-repair')
OLD = {'execution_order': [1, 2]}
GROUPS = object()


class IntSubclass(int):
    pass


def make_frame():
    return {
        'revision': 1, 'calls': 2, 'rows': ['rows'],
        'pulse': {'interruption': 1, 'call_counts': [2, 2, 2]},
    }


class GapNativeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.marker = self.folder/'interrupted.json'
        self.marker.write_text('{}', encoding='utf-8')

    def path(self, index, lane):
        return self.folder/(STEMS[index].format(lane) + '.json')

    def run_gate(self, native, lane=1, module=pending_carry, frame=None,
                 old=None, marker=None):
        """Run the public function; native=... keeps the module's own binding."""
        select = Mock(return_value=lane)
        content = {'head': 'head', 'phase': 'go'} if marker is None else marker
        bound = module._native_call if native is ... else native
        with patch.object(module, 'select_lane', select), \
                patch.object(module, 'load', Mock(return_value=content)), \
                patch.object(module, 'digest', Mock(return_value='head')), \
                patch.object(module, '_native_call', bound):
            result = module.approved_before_dispatch(
                self.folder, OLD if old is None else old,
                make_frame() if frame is None else frame, GROUPS)
        return result, select

    def test_empty_gap_returns_lane_in_both_directions(self):
        for lane in (1, 2):
            with self.subTest(lane=lane):
                native = Mock(return_value=lane)
                result, select = self.run_gate(native, lane)
                self.assertEqual(result, lane)
                self.assertIs(type(result), int)
                native.assert_called_once_with('ccc_carry_gap', lane, 0)
                select.assert_called_once_with(['rows'], GROUPS, interrupted=True)

    def test_each_file_sets_only_its_bit_in_both_directions(self):
        for lane in (1, 2):
            for index in range(4):
                with self.subTest(lane=lane, index=index):
                    path = self.path(index, 3 - lane)
                    path.write_text('{}', encoding='utf-8')
                    try:
                        native = Mock(return_value=0)
                        result, _ = self.run_gate(native, lane)
                    finally:
                        path.unlink()
                    self.assertIsNone(result)
                    native.assert_called_once_with(
                        'ccc_carry_gap', lane, 1 << index)

    def test_own_lane_files_do_not_block(self):
        for index in range(4):
            self.path(index, 1).write_text('{}', encoding='utf-8')
        native = Mock(return_value=1)
        self.assertEqual(self.run_gate(native, 1)[0], 1)
        native.assert_called_once_with('ccc_carry_gap', 1, 0)

    def test_broken_symlinks_count_as_present(self):
        for lane in (1, 2):
            for index in range(4):
                with self.subTest(lane=lane, index=index):
                    path = self.path(index, 3 - lane)
                    os.symlink(str(self.folder/'missing'), str(path))
                    try:
                        self.assertFalse(path.exists())
                        native = Mock(return_value=0)
                        result, _ = self.run_gate(native, lane)
                    finally:
                        path.unlink()
                    self.assertIsNone(result)
                    native.assert_called_once_with(
                        'ccc_carry_gap', lane, 1 << index)

    def test_checks_stop_at_first_present_file(self):
        for lane in (1, 2):
            paths = [self.path(index, 3 - lane) for index in range(4)]
            for first in range(5):
                with self.subTest(lane=lane, first=first):
                    # Every later file exists too; only the first may be seen.
                    present = paths[first:]
                    lexists = Mock(side_effect=lambda path: path in present)
                    native = Mock(return_value=0 if present else lane)
                    with patch.object(pending_carry.os.path, 'lexists', lexists):
                        result, _ = self.run_gate(native, lane)
                    self.assertEqual(
                        [call[0][0] for call in lexists.call_args_list],
                        paths[:first + 1])
                    mask = 1 << first if present else 0
                    native.assert_called_once_with('ccc_carry_gap', lane, mask)
                    self.assertEqual(result, None if present else lane)

    def assert_python_result(self, make_native):
        """Check both lanes, with and without a blocking file."""
        for lane in (1, 2):
            path = self.path(0, 3 - lane)
            native = make_native()
            result, _ = self.run_gate(native, lane)
            self.assertEqual(result, lane)
            self.assertIs(type(result), int)
            path.write_text('{}', encoding='utf-8')
            try:
                blocked = make_native()
                self.assertIsNone(self.run_gate(blocked, lane)[0])
            finally:
                path.unlink()
            for mock in (native, blocked):
                if mock is not None:
                    self.assertEqual(mock.call_count, 1)

    def test_wrong_answers_keep_python_result(self):
        answers = (0, 1, 2, 3, -1, None, True, False, 0.0, 1.0, 2.0, '1',
                   IntSubclass(0), IntSubclass(1), IntSubclass(2), object())
        for answer in answers:
            with self.subTest(answer=answer, kind=type(answer)):
                self.assert_python_result(lambda: Mock(return_value=answer))

    def test_only_exact_int_is_accepted_from_native(self):
        for answer in (None, True, False, 1.0, '1', IntSubclass(1)):
            with self.subTest(answer=answer, kind=type(answer)):
                with patch.object(pending_carry, '_native_call',
                                  Mock(return_value=answer)):
                    self.assertIsNone(pending_carry._native_gap(1, 0))
        for answer in (0, 1, 2):
            with patch.object(pending_carry, '_native_call',
                              Mock(return_value=answer)):
                self.assertEqual(pending_carry._native_gap(1, 0), answer)

    def test_missing_helper_and_call_errors_keep_python_result(self):
        self.assert_python_result(lambda: None)
        for error in (RuntimeError('failed'), OSError('failed'),
                      AttributeError('missing symbol')):
            with self.subTest(error=error):
                self.assert_python_result(lambda: Mock(side_effect=error))

    def test_import_errors_keep_python_result(self):
        # None blocks the import; an empty module lacks the call attribute.
        for native_module in (None, types.ModuleType('native_metrics')):
            with self.subTest(native_module=native_module):
                spec = importlib.util.spec_from_file_location(
                    'pending_carry_without_native', pending_carry.__file__)
                module = importlib.util.module_from_spec(spec)
                with patch.dict(sys.modules, {'native_metrics': native_module}):
                    spec.loader.exec_module(module)
                self.assertIsNone(module._native_call)
                self.assertEqual(self.run_gate(..., 2, module)[0], 2)
                path = self.path(3, 1)
                path.write_text('{}', encoding='utf-8')
                try:
                    self.assertIsNone(self.run_gate(..., 2, module)[0])
                finally:
                    path.unlink()

    def assert_rejected_early(self, **options):
        native = Mock(return_value=1)
        lexists = Mock(return_value=False)
        with patch.object(pending_carry.os.path, 'lexists', lexists):
            result, select = self.run_gate(native, **options)
        self.assertIsNone(result)
        native.assert_not_called()
        lexists.assert_not_called()
        return select

    def test_failed_gates_skip_file_checks_and_native(self):
        good = make_frame()
        cases = [
            {'frame': dict(good, revision=2)},
            {'frame': dict(good, pulse={})},
            {'frame': dict(good, pulse=dict(good['pulse'], interruption=2))},
            {'frame': dict(good, pulse=dict(good['pulse'], call_counts=[2, 2, 1]))},
            {'old': {'execution_order': []}},
            {'marker': {'head': 'other', 'phase': 'go'}},
            {'marker': {'head': 'head', 'phase': 'stop'}},
        ]
        for options in cases:
            with self.subTest(options=options):
                self.assert_rejected_early(**options).assert_not_called()

    def test_unselected_lane_skips_file_checks_and_native(self):
        self.assert_rejected_early(lane=None).assert_called_once_with(
            ['rows'], GROUPS, interrupted=True)

    def test_missing_or_symlinked_marker_is_rejected(self):
        target = self.folder/'target.json'
        self.marker.rename(target)
        self.assert_rejected_early().assert_not_called()
        os.symlink(str(target), str(self.marker))
        self.assert_rejected_early().assert_not_called()


if __name__ == '__main__':
    unittest.main()
