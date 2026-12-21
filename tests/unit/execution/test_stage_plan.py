"""Validate native stage plans and preserve scheduling fallback behavior."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, call, patch


_SOURCE = Path(__file__).resolve().parents[3] / 'wave/execution/scheduling/handoff.py'
_SPEC = importlib.util.spec_from_file_location('stage_plan_handoff', _SOURCE)
handoff = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(handoff)


class IntSubclass(int):
    pass


class StagePlanTests(unittest.TestCase):
    def setUp(self):
        native = types.ModuleType('native_metrics')
        self.native_call = Mock(side_effect=self._legacy_call)
        native.call = self.native_call
        modules = patch.dict(sys.modules, {'native_metrics': native})
        modules.start()
        self.addCleanup(modules.stop)

    def _legacy_call(self, name, n, lo, hi, done=0, busy=0):
        if name == 'ccc_stage_plan':
            return None
        self.assertEqual(name, 'ccc_ready')
        self.assertEqual(busy, 0)
        rows = [
            ((lo if i < 4 else hi) >> (8 * (i % 4))) & 0xff
            for i in range(n)
        ]
        return sum(
            1 << i for i, row in enumerate(rows)
            if not done & (1 << i) and row & done == row
        )

    def _plan_result(self, result):
        def invoke(name, *args):
            if name == 'ccc_stage_plan':
                return result
            return self._legacy_call(name, *args)
        self.native_call.side_effect = invoke

    def _table(self, deps, groups):
        return {
            'nodes': [
                {'id': f'lane-{i}',
                 'depends_on': [f'lane-{dep}' for dep in row]}
                for i, row in enumerate(deps, 1)
            ],
            'groups': [[f'lane-{i}' for i in group] for group in groups],
        }

    def test_valid_plans_use_exactly_one_native_call(self):
        cases = [
            ([[]], [[1]], 0x1, 0, 0),
            ([[], []], [[1, 2]], 0x11, 0, 0),
            ([[], [1]], [[1], [2]], 0x21, 0x0100, 0),
            ([[] for _ in range(8)], [list(range(1, 9))],
             0x11111111, 0, 0),
            ([[], [1], [1], [2, 3]], [[1], [2, 3], [4]],
             0x3221, 0x06010100, 0),
            ([[], [1], [2], [1, 3]], [[1], [2], [3], [4]],
             0x4321, 0x05020100, 0),
            ([[3], [], [], [2]], [[2, 3], [1, 4]],
             0x2112, 0x02000004, 0),
            ([[]] + [[i] for i in range(1, 8)],
             [[i] for i in range(1, 9)],
             0x87654321, 0x04020100, 0x40201008),
            ([[i + 1] for i in range(1, 8)] + [[]],
             [[i] for i in range(8, 0, -1)],
             0x12345678, 0x10080402, 0x00804020),
        ]
        for deps, groups, plan, lo, hi in cases:
            with self.subTest(deps=deps):
                self.native_call.reset_mock()
                self._plan_result(plan)
                self.assertEqual(handoff.stages(self._table(deps, groups), len(deps)), groups)
                self.native_call.assert_called_once_with('ccc_stage_plan', len(deps), lo, hi)

    def test_groups_keep_original_id_order(self):
        self._plan_result(0x121)
        self.assertEqual(
            handoff._levels(['z', 'a', 'm'], [[], ['z'], []]),
            [['z', 'm'], ['a']],
        )
        self.native_call.assert_called_once_with('ccc_stage_plan', 3, 0x0100, 0)

    def _assert_chain_fallback(self):
        self.assertEqual(
            handoff.stages(self._table([[], [1], [2]], [[1], [2], [3]]), 3),
            [[1], [2], [3]],
        )
        self.assertEqual(self.native_call.call_args_list, [
            call('ccc_stage_plan', 3, 0x020100, 0),
            call('ccc_ready', 3, 0x020100, 0, 0, 0),
            call('ccc_ready', 3, 0x020100, 0, 1, 0),
            call('ccc_ready', 3, 0x020100, 0, 3, 0),
        ])

    def test_old_library_without_optional_export_uses_ready(self):
        self._assert_chain_fallback()

    def test_stage_call_exception_uses_ready(self):
        def invoke(name, *args):
            if name == 'ccc_stage_plan':
                raise RuntimeError('optional export failed')
            return self._legacy_call(name, *args)
        self.native_call.side_effect = invoke
        self._assert_chain_fallback()

    def test_malformed_plans_use_ready(self):
        invalid = [
            None, -1, -2, True, False, 0x321 * 1.0, '801', [], {},
            IntSubclass(0x321), 0, 0x021, 0x301, 0x031,
            0x421, 0x921, 0xf21, 0x221, 0x123, 0x311, 0x322,
            0x1321, (1 << 100) | 0x321,
        ]
        for result in invalid:
            with self.subTest(result=result):
                self.native_call.reset_mock()
                self._plan_result(result)
                self._assert_chain_fallback()

    def test_bad_ready_results_retain_python_fallback(self):
        for result in [None, -1, True, 0, 8, 1.0]:
            with self.subTest(result=result):
                self.native_call.reset_mock()
                self.native_call.side_effect = None
                self.native_call.return_value = result
                self._assert_chain_fallback()

    def test_native_exceptions_retain_python_fallback(self):
        self.native_call.side_effect = RuntimeError('native unavailable')
        self._assert_chain_fallback()

    def test_missing_native_module_retain_python_fallback(self):
        with patch.dict(sys.modules, {'native_metrics': None}):
            self.assertEqual(
                handoff.stages(self._table([[], [1], [2]], [[1], [2], [3]]), 3),
                [[1], [2], [3]],
            )
        self.native_call.assert_not_called()

    def test_non_native_sizes_keep_python_behavior(self):
        self.assertEqual(handoff._levels([], []), [])
        ids = [f'lane-{i}' for i in range(9)]
        self.assertEqual(handoff._levels(ids, [[] for _ in ids]), [ids])
        self.native_call.assert_not_called()

    def test_cycles_preserve_errors_even_for_fabricated_plans(self):
        for deps, plan in [([[2], [1]], 0x21), ([[2], [1], []], 0x121)]:
            for result in [-2, None, plan]:
                with self.subTest(deps=deps, result=result):
                    self.native_call.reset_mock()
                    self._plan_result(result)
                    with self.assertRaisesRegex(ValueError, '^dependency cycle$'):
                        handoff.stages(self._table(deps, []), len(deps))
                    names = [item.args[0] for item in self.native_call.call_args_list]
                    self.assertEqual(names.count('ccc_stage_plan'), 1)
                    self.assertEqual(names.count('ccc_ready'), len(deps) - 1)

    def test_cycle_errors_survive_native_failure(self):
        self.native_call.side_effect = RuntimeError('native unavailable')
        with self.assertRaisesRegex(ValueError, '^dependency cycle$'):
            handoff.stages(self._table([[2], [1], []], []), 3)

    def test_valid_plan_does_not_bypass_group_validation(self):
        groups = [
            None, ('lane-1',), [[]], [('lane-1',)], [[1]],
            [['lane-1'], ['lane-2']], [['lane-2', 'lane-1']], [],
        ]
        for invalid in groups:
            with self.subTest(groups=invalid):
                self.native_call.reset_mock()
                self._plan_result(0x11)
                table = self._table([[], []], [[1, 2]])
                table['groups'] = invalid
                with self.assertRaisesRegex(ValueError, 'group'):
                    handoff.stages(table, 2)
                self.native_call.assert_called_once_with('ccc_stage_plan', 2, 0, 0)

    def test_validation_still_precedes_native_calls(self):
        for deps, message in [([[1]], 'self dependency'), ([[2]], 'unknown dependency')]:
            with self.subTest(deps=deps):
                with self.assertRaisesRegex(ValueError, message):
                    handoff.stages(self._table(deps, []), len(deps))
        for count in [True, 0, 9]:
            with self.subTest(count=count):
                with self.assertRaises(ValueError):
                    handoff.stages({'nodes': [], 'groups': []}, count)
        self.assertEqual(handoff.stages(None, 2), [[1, 2]])
        self.native_call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
