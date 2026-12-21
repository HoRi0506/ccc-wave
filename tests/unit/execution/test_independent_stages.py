"""Independent-lane fast path of the native stage plan, with native calls mocked."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

_SOURCE = (Path(__file__).resolve().parents[3]
           / 'wave' / 'execution' / 'scheduling' / 'handoff.py')
_SPEC = importlib.util.spec_from_file_location('independent_stages_handoff', _SOURCE)
handoff = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(handoff)


def names(count):
    return ['n%d' % i for i in range(1, count + 1)]


def ones(count):
    return int('1' * count, 16)


def native(**kwargs):
    """Install a fake native_metrics whose call is a Mock; return (patch, call)."""
    module = types.ModuleType('native_metrics')
    module.call = mock.Mock(**kwargs)
    return mock.patch.dict(sys.modules, {'native_metrics': module}), module.call


def damaged_plans(count):
    good = ones(count)
    plans = [None, True, False, float(good), str(good), -1, 0,
             1 << (4 * count), good | (1 << (4 * count))]
    for lane in range(count):
        cleared = good & ~(0xf << (4 * lane))
        plans.extend(cleared | (depth << (4 * lane)) for depth in (0, 2, 9, 15))
    return plans


class IndependentStagesTest(unittest.TestCase):
    def test_exact_plan_returns_one_copied_stage(self):
        for count in range(1, 9):
            with self.subTest(count=count):
                ids = names(count)
                patch, call = native(return_value=ones(count))
                with patch:
                    result = handoff._stage_levels(ids, [0] * count)
                self.assertEqual(result, [names(count)])
                self.assertIsNot(result[0], ids)
                call.assert_called_once_with('ccc_stage_plan', count, 0, 0)

    def test_public_stages_use_a_single_native_call(self):
        for count in range(1, 9):
            with self.subTest(count=count):
                table = {
                    'nodes': [{'id': key, 'depends_on': []} for key in names(count)],
                    'groups': [names(count)],
                }
                patch, call = native(return_value=ones(count))
                with patch:
                    result = handoff.stages(table, count)
                self.assertEqual(result, [list(range(1, count + 1))])
                call.assert_called_once_with('ccc_stage_plan', count, 0, 0)

    def test_damaged_plans_are_rejected(self):
        for count in range(1, 9):
            for plan in damaged_plans(count):
                with self.subTest(count=count, plan=plan):
                    patch, call = native(return_value=plan)
                    with patch:
                        result = handoff._stage_levels(names(count), [0] * count)
                    self.assertIsNone(result)
                    call.assert_called_once_with('ccc_stage_plan', count, 0, 0)

    def test_damaged_plan_falls_back_to_native_readiness(self):
        for count in range(1, 9):
            for plan in damaged_plans(count):
                with self.subTest(count=count, plan=plan):
                    patch, call = native(side_effect=[plan, (1 << count) - 1])
                    with patch:
                        result = handoff._levels(names(count), [[]] * count)
                    self.assertEqual(result, [names(count)])
                    self.assertEqual(call.call_args_list, [
                        mock.call('ccc_stage_plan', count, 0, 0),
                        mock.call('ccc_ready', count, 0, 0, 0, 0),
                    ])

    def test_old_library_without_stage_plan_uses_readiness(self):
        for count in range(1, 9):
            with self.subTest(count=count):
                patch, call = native(
                    side_effect=[AttributeError('ccc_stage_plan'), (1 << count) - 1])
                with patch:
                    result = handoff._levels(names(count), [[]] * count)
                self.assertEqual(result, [names(count)])
                self.assertEqual(call.call_count, 2)

    def test_missing_module_or_call_uses_python(self):
        for label, module in (('module', None),
                              ('call', types.ModuleType('native_metrics'))):
            for count in range(1, 9):
                with self.subTest(missing=label, count=count):
                    ids = names(count)
                    with mock.patch.dict(sys.modules, {'native_metrics': module}):
                        self.assertIsNone(handoff._stage_levels(ids, [0] * count))
                        self.assertEqual(handoff._levels(ids, [[]] * count), [ids])


class DependentStagesTest(unittest.TestCase):
    def cases(self):
        eight = names(8)
        return (
            ('low chain', names(3), [[], ['n1'], ['n1', 'n2']], 0x321,
             (0x030100, 0), [['n1'], ['n2'], ['n3']]),
            ('high row only', eight, [[] for _ in range(7)] + [['n1']], 0x21111111,
             (0, 1 << 24), [eight[:7], ['n8']]),
            ('low row only', eight, [['n8']] + [[] for _ in range(7)], 0x11111112,
             (0x80, 0), [eight[1:], ['n1']]),
        )

    def test_valid_dependency_plan_is_kept(self):
        for label, ids, deps, plan, (lo, hi), expected in self.cases():
            with self.subTest(label):
                patch, call = native(return_value=plan)
                with patch:
                    self.assertEqual(handoff._levels(ids, deps), expected)
                call.assert_called_once_with('ccc_stage_plan', len(ids), lo, hi)

    def test_all_ones_plan_is_rejected_with_dependencies(self):
        for label, ids, deps, _plan, _words, expected in self.cases():
            with self.subTest(label):
                patch, _call = native(return_value=ones(len(ids)))
                with patch:
                    rows = handoff._ready_rows(ids, deps)
                    self.assertIsNone(handoff._stage_levels(ids, rows))
                patch, _call = native(side_effect=RuntimeError('unavailable'))
                with patch:
                    self.assertEqual(handoff._levels(ids, deps), expected)

    def test_cycle_is_still_an_error(self):
        patch, _call = native(return_value=ones(2))
        with patch, self.assertRaisesRegex(ValueError, 'dependency cycle'):
            handoff._levels(names(2), [['n2'], ['n1']])


if __name__ == '__main__':
    unittest.main()
