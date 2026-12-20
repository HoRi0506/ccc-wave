"""Legacy single-message packing parity for wave/usage/reply_body.py."""

import importlib.util
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

_PATH = Path(__file__).resolve().parents[3] / 'wave' / 'usage' / 'reply_body.py'
_TOTALS = (4, 64, 2047, 2048, 2049, 8191, 8192, 8193)
_REASONING = {'type': 'item.completed', 'item': {'type': 'reasoning'}}
_MESSAGE = {'type': 'item.completed',
            'item': {'type': 'agent_message', 'text': 'ok'}}


def _load():
    spec = importlib.util.spec_from_file_location('packing_reply_body', _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = _load()


def _legacy(before, after):
    return (b'\x01\x02' + b'\x05' * before + b'\x06'
            + b'\x05' * after + b'\x03')


def _befores(body):
    values = set()
    for before in (0, 1, 1023, 1024, 1025, body // 2, body):
        for candidate in (before, body - before):
            if 0 <= candidate <= body:
                values.add(candidate)
    return sorted(values)


def _events(total, positions, bad=None):
    events = [_REASONING] * total
    for position in positions:
        events[position] = _MESSAGE
    if bad is not None:
        events[bad] = 'bad'
    return events


def _tag(event, index, size):
    return MODULE._interior_tag(event)


class PackSingleTest(unittest.TestCase):
    def test_block_is_fixed_reasoning_bytes(self):
        self.assertIs(type(MODULE._PACK_BLOCK), bytes)
        self.assertEqual(MODULE._PACK_BLOCK, b'\x05' * 1024)

    def test_helper_matches_legacy_bytes(self):
        for total in _TOTALS:
            for before in _befores(total - 4):
                after = total - 4 - before
                with self.subTest(total=total, before=before):
                    packed = MODULE._pack_single(before, after)
                    self.assertIs(type(packed), bytes)
                    self.assertEqual(len(packed), total)
                    self.assertEqual(packed, _legacy(before, after))

    def test_noncompact_single_scans_use_helper(self):
        for total in _TOTALS:
            for before in _befores(total - 4):
                after = total - 4 - before
                events = _events(total, (before + 2,))
                expected = (_legacy(before, after), 1, total - 3)
                with self.subTest(total=total, before=before):
                    with mock.patch.object(
                            MODULE, '_pack_single',
                            wraps=MODULE._pack_single) as helper:
                        self.assertEqual(MODULE.scan(events, _tag), expected)
                        self.assertEqual(
                            MODULE._scan(events, None, compact=False),
                            expected)
                    self.assertEqual(helper.call_count, 2)
                    helper.assert_called_with(before, after)

    def test_compact_and_error_scans_skip_helper(self):
        total = 8192
        cases = (
            (_events(total, (2,)), True, (True, 1, total - 3)),
            (_events(total, ()), False, (None, 0, total - 3)),
            (_events(total, (2, total - 2)), False, (None, 2, total - 3)),
            (_events(total, (), bad=2), False, (None, 0, 0)),
            (_events(total, (2,), bad=3), False, (None, 1, 1)),
            (_events(total, (2,), bad=total - 2), True,
             (None, 1, total - 4)),
        )
        for index, (events, compact, expected) in enumerate(cases):
            with self.subTest(case=index):
                with mock.patch.object(
                        MODULE, '_pack_single',
                        wraps=MODULE._pack_single) as helper:
                    self.assertEqual(
                        MODULE._scan(events, None, compact=compact), expected)
                    if not compact:
                        self.assertEqual(MODULE.scan(events, _tag), expected)
                helper.assert_not_called()

    def test_largest_legacy_pack_stays_below_target(self):
        MODULE._pack_single(1023, 7165)
        tracemalloc.start()
        try:
            packed = MODULE._pack_single(1023, 7165)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(packed, _legacy(1023, 7165))
        self.assertLess(peak, 13 * 1024)


if __name__ == '__main__':
    unittest.main()
