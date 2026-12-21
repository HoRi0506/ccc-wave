"""Check cleanup selection semantics and single-pass generation validation."""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import queue_cleanup


GENERATION = '0123456789abcdef' * 2


class StringSubclass(str):
    pass


class IntSubclass(int):
    pass


class TrackedGenerations:
    def __init__(self, items):
        self.items = items
        self.iterations = 0
        self.reads = [0] * len(items)

    def __len__(self):
        return len(self.items)

    def __iter__(self):
        self.iterations += 1
        if self.iterations > 1:
            raise AssertionError('generations iterated more than once')
        for i in range(len(self.items)):
            self.reads[i] += 1
            yield self.items[i]


class BatchSelection(unittest.TestCase):
    def check_selection(self, generations, inherited, expected, native_result):
        call = Mock(side_effect=[native_result])
        with patch.dict(sys.modules, {'native_metrics': SimpleNamespace(call=call)}):
            result = queue_cleanup._selection_mask(generations, inherited)
        self.assertIs(type(result), int)
        self.assertEqual(result, expected)
        call.assert_called_once_with('ccc_cleanup_mask', len(generations), expected, inherited)

    def test_normal_masks_at_measured_widths(self):
        for width in (0, 1, 4, 8):
            for eligible in range(1 << width):
                generations = [
                    format(i + 1, '032x') if eligible & (1 << i) else None
                    for i in range(width)
                ]
                inherited = ((1 << width) - 1) ^ eligible
                with self.subTest(width=width, eligible=eligible):
                    self.check_selection(generations, inherited,
                                         eligible & ~inherited, eligible)

    def test_contradictory_inherited_bits_preserve_truthy_selection(self):
        for inherited in (1, 4, 5, 7, -1, 1 << 20):
            with self.subTest(inherited=inherited):
                self.check_selection([GENERATION, None, GENERATION], inherited, 5, 0)

    def test_nonstandard_inherited_values_are_forwarded_unchanged(self):
        for inherited in (None, 'inherited', object()):
            with self.subTest(inherited=inherited):
                self.check_selection([GENERATION], inherited, 1, 0)

    def test_wrong_native_results_preserve_exact_python_int(self):
        for generations, expected in (([], 0), ([GENERATION, None, GENERATION], 5)):
            results = (None, False, True, float(expected), str(expected),
                       IntSubclass(expected), -1, expected ^ 1, expected | 256)
            for result in results:
                with self.subTest(expected=expected, result=result, kind=type(result)):
                    self.check_selection(generations, 0, expected, result)

    def test_native_exceptions_preserve_selection(self):
        for generations, expected in (([], 0), ([None, GENERATION], 2)):
            for error in (OSError('native'), RuntimeError('native'), ImportError('native')):
                with self.subTest(expected=expected, error=error):
                    self.check_selection(generations, 0, expected, error)

    def test_missing_native_module_preserves_selection(self):
        with patch.dict(sys.modules, {'native_metrics': None}):
            result = queue_cleanup._selection_mask([None, GENERATION], 2)
        self.assertIs(type(result), int)
        self.assertEqual(result, 2)

    def test_valid_generations_are_read_once(self):
        for width in (0, 1, 4, 8):
            for populated in (False, True):
                items = [GENERATION if populated and i % 2 == 0 else None
                         for i in range(width)]
                expected = sum(1 << i for i, item in enumerate(items) if item)
                generations = TrackedGenerations(items)
                with self.subTest(width=width, populated=populated):
                    self.check_selection(generations, 0, expected, expected)
                    self.assertEqual(generations.iterations, 1)
                    self.assertEqual(generations.reads, [1] * width)

    def test_oversized_input_is_not_iterated_or_sent_to_native(self):
        generations = TrackedGenerations([GENERATION] * 9)
        call = Mock()
        with patch.dict(sys.modules, {'native_metrics': SimpleNamespace(call=call)}):
            self.assertIsNone(queue_cleanup._selection_mask(generations, 0))
        self.assertEqual(generations.iterations, 0)
        self.assertEqual(generations.reads, [0] * 9)
        call.assert_not_called()

    def test_invalid_generations_stop_validation_without_native_call(self):
        invalid = (False, True, 0, 1, 1.0, b'a' * 32, [], {}, object(),
                   '', 'a' * 31, 'a' * 33, 'A' * 32, 'g' * 32,
                   'a' * 31 + '\n', 'a' * 32 + '\n', '\uff41' * 32,
                   StringSubclass('a' * 32))
        for item in invalid:
            generations = TrackedGenerations([GENERATION, item, GENERATION])
            call = Mock()
            with self.subTest(item=item), \
                    patch.dict(sys.modules, {'native_metrics': SimpleNamespace(call=call)}):
                self.assertIsNone(queue_cleanup._selection_mask(generations, 0))
                self.assertEqual(generations.iterations, 1)
                self.assertEqual(generations.reads, [1, 1, 0])
                call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
