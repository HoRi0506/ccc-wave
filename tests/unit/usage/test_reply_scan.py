"""Focused flat-install checks for reply body preparation."""

import ctypes
import importlib
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "wave" / "usage"))
try:
    reply_body = importlib.import_module("reply_body")
finally:
    sys.path.pop(0)


def _events(size, positions=()):
    events = [1, 2] + [5] * (size - 3) + [3]
    for position in positions:
        events[position] = 6
    return events


class ReplyScanTests(unittest.TestCase):
    def _scan(self, events, stop=None):
        calls = []

        def tag(event, index, size):
            self.assertEqual(size, len(events))
            self.assertIs(event, events[index])
            calls.append(index)
            return event

        with mock.patch.object(
            reply_body, "bytearray", create=True,
            side_effect=AssertionError("per-frame buffer allocated"),
        ), mock.patch.object(
            reply_body, "bytes", create=True,
            side_effect=AssertionError("buffer converted to bytes"),
        ):
            result = reply_body.scan(events, tag)
        end = len(events) - 1 if stop is None else stop + 1
        self.assertEqual(calls, list(range(2, end)))
        return result

    def _route(self, events, result=4, export=True, original=True,
               signature=True):
        body = mock.Mock(return_value=result)
        body.argtypes = [ctypes.c_int64] * 3 if signature else []
        body.restype = ctypes.c_int64
        functions = {reply_body.REPLY_BODY: body} if export else {}
        load = mock.Mock(return_value=functions)
        native = SimpleNamespace(_load=load, _ctypes=ctypes)
        reply = mock.Mock(return_value=object() if original else None)
        full = mock.Mock(return_value="full")
        calls = []

        def tag(event, index, size):
            self.assertEqual(size, len(events))
            self.assertIs(event, events[index])
            calls.append(index)
            return event

        label = reply_body.route(events, native, reply, tag, full)
        return SimpleNamespace(label=label, body=body, full=full, load=load,
                               reply=reply, calls=calls, functions=functions)

    def test_single_message_reconstruction_every_position_at_64(self):
        for position in range(2, 63):
            with self.subTest(position=position):
                events = _events(64, (position,))
                self.assertEqual(self._scan(events), (bytes(events), 1, 61))

    def test_single_message_reconstruction_at_maximum_edges(self):
        for position in (2, 3, 4096, 8189, 8190):
            with self.subTest(position=position):
                events = _events(8192, (position,))
                self.assertEqual(self._scan(events), (bytes(events), 1, 8189))

    def test_complete_missing_and_multiple_have_no_packed_buffer(self):
        for positions in ((), (2, 3), (2, 30, 62), tuple(range(2, 63))):
            with self.subTest(positions=positions):
                self.assertEqual(self._scan(_events(64, positions)),
                                 (None, len(positions), 61))
        self.assertEqual(self._scan(_events(8192)), (None, 0, 8189))

    def test_invalid_stops_with_exact_prefix_counts_and_no_buffer(self):
        cases = ((2, ()), (3, (2,)), (4, (2, 3)),
                 (30, (2, 5, 10)), (62, (2, 31)))
        for invalid, positions in cases:
            with self.subTest(invalid=invalid, positions=positions):
                events = _events(64, positions)
                events[invalid] = 4
                if invalid < 62:
                    events[invalid + 1] = 6
                self.assertEqual(self._scan(events, stop=invalid),
                                 (None, len(positions), invalid - 2))

    def test_all_other_tags_stop_after_multiple_messages(self):
        for value in (0, 1, 2, 3, 4, 7, None, "5"):
            with self.subTest(value=value):
                events = _events(64, (2, 3, 31))
                events[30] = value
                self.assertEqual(self._scan(events, stop=30), (None, 2, 28))

    def test_route_diagnoses_from_complete_or_invalid_counts(self):
        cases = (
            (64, (), None, 4, (61, 61, 0)),
            (8192, (), None, 4, (8189, 8189, 0)),
            (64, (2, 3), None, 5, (61, 59, 2)),
            (64, (), 2, 3, (61, 0, 0)),
            (64, (2,), 3, 3, (61, 0, 1)),
            (64, (2, 3), 4, 3, (61, 0, 2)),
            (64, (2, 5, 10), 30, 3, (61, 25, 3)),
        )
        for size, positions, invalid, result, counts in cases:
            with self.subTest(size=size, positions=positions, invalid=invalid):
                events = _events(size, positions)
                if invalid is not None:
                    events[invalid] = 4
                routed = self._route(events, result=result)
                self.assertEqual(routed.label, reply_body._LABELS[result])
                routed.body.assert_called_once_with(*counts)
                routed.full.assert_not_called()
                routed.load.assert_called_once_with()
                routed.reply.assert_called_once_with(routed.functions)
                end = size - 1 if invalid is None else invalid + 1
                self.assertEqual(routed.calls,
                                 [0, 1, size - 1] + list(range(2, end)))

    def test_route_single_message_passes_reconstruction_to_full(self):
        for size, position in ((64, 2), (64, 31), (64, 62),
                               (8192, 2), (8192, 8190)):
            with self.subTest(size=size, position=position):
                events = _events(size, (position,))
                routed = self._route(events, signature=False)
                self.assertEqual(routed.label, "full")
                routed.full.assert_called_once_with(
                    events, routed.functions, bytes(events))
                routed.body.assert_not_called()
                routed.load.assert_called_once_with()
                routed.reply.assert_called_once_with(routed.functions)
                self.assertEqual(routed.calls,
                                 [0, 1, size - 1] + list(range(2, size - 1)))

    def test_legacy_full_paths_do_not_scan(self):
        for export, original in ((False, True), (True, False)):
            with self.subTest(export=export, original=original):
                events = _events(64)
                routed = self._route(events, export=export, original=original)
                self.assertEqual(routed.label, "full")
                routed.full.assert_called_once_with(events, routed.functions)
                routed.body.assert_not_called()
                routed.load.assert_called_once_with()
                self.assertEqual(routed.calls, [0, 1, 63])
                if export:
                    routed.reply.assert_called_once_with(routed.functions)
                else:
                    routed.reply.assert_not_called()

    def test_invalid_signature_keeps_fallback(self):
        routed = self._route(_events(64), signature=False)
        self.assertIsNone(routed.label)
        routed.body.assert_not_called()
        routed.full.assert_not_called()
        self.assertEqual(routed.calls, [0, 1, 63] + list(range(2, 63)))

    def test_unexpected_native_results_keep_fallback(self):
        for result in (None, True, 4.0, 3, 5):
            with self.subTest(result=result):
                routed = self._route(_events(64), result=result)
                self.assertIsNone(routed.label)
                routed.body.assert_called_once_with(61, 61, 0)
                routed.full.assert_not_called()

    def test_ineligible_inputs_do_not_load_native(self):
        for events in ([], [5] * 63, [5] * 8193, tuple(_events(64))):
            with self.subTest(size=len(events), kind=type(events)):
                routed = self._route(events)
                self.assertIsNone(routed.label)
                routed.load.assert_not_called()
                routed.full.assert_not_called()
                routed.body.assert_not_called()
                self.assertEqual(routed.calls, [])

    def test_invalid_boundaries_preserve_callback_order(self):
        for index in (0, 1, 63):
            with self.subTest(index=index):
                events = _events(64)
                events[index] = 5
                routed = self._route(events)
                self.assertIsNone(routed.label)
                routed.load.assert_not_called()
                routed.full.assert_not_called()
                routed.body.assert_not_called()
                self.assertEqual(routed.calls, [0, 1, 63])


if __name__ == "__main__":
    unittest.main()
