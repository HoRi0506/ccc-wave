"""Check structural classification of a saved review receipt."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import execution_check

NAMES = ('session', 'role', 'request', 'reply', 'ordinal')
NATIVE = (None, -1, 0, 1, 2, 3, True, 3.0, OSError('native'), RuntimeError('native'))


class ReceiptShape(unittest.TestCase):
    def check(self, loaded, ordered, kind, fields, expected):
        for native in NATIVE:
            with self.subTest(kind=kind, fields=fields, ordered=ordered, native=native), \
                    patch.object(execution_check, 'load', side_effect=[loaded]) as load, \
                    patch.object(execution_check.native_metrics, 'call',
                                 side_effect=[native]) as call:
                if expected:
                    with self.assertRaises(ValueError) as caught:
                        execution_check.load_saved_review('receipt', ordered)
                    self.assertEqual(str(caught.exception),
                                     execution_check.SHAPE_ERRORS[expected])
                else:
                    self.assertIs(execution_check.load_saved_review('receipt', ordered), loaded)
                load.assert_called_once_with('receipt')
                call.assert_called_once_with('ccc_receipt_shape', kind, fields, ordered)

    def test_every_field_combination(self):
        for ordered in (0, 1):
            for fields in range(32):
                item = {name: None for i, name in enumerate(NAMES) if fields & (1 << i)}
                complete = all(name in item for name in NAMES[:4 + ordered])
                self.check(item, ordered, 2, fields, 0 if complete else 3)

    def test_unreadable_and_non_object(self):
        for ordered in (0, 1):
            for error in (OSError('x'), ValueError('x'), RecursionError('x')):
                self.check(error, ordered, 0, 0, 1)
            for item in (None, [], list(NAMES), 'session', 1):
                self.check(item, ordered, 1, 0, 2)

    def test_reasons_are_distinct_and_hide_contents(self):
        reasons = execution_check.SHAPE_ERRORS
        self.assertEqual(set(reasons), {1, 2, 3})
        self.assertEqual(len(set(reasons.values())), 3)
        self.assertTrue(all('automatic retry blocked' in text for text in reasons.values()))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'review-1.json'
            path.write_text('{"session": "private')
            with self.assertRaises(ValueError) as caught:
                execution_check.load_saved_review(path, 1)
        self.assertEqual(str(caught.exception), reasons[1])
        self.assertIsNone(caught.exception.__context__)


if __name__ == '__main__':
    unittest.main()
