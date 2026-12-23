"""Event sequences sent by queue_journal for the retained and legacy protocols."""

import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import dispatch_signal as ds

RETAINED = {249: 659, 250: 123, 129: 456, 251: 0}
LEGACY = {249: -1, 0: 123, 1: 456, 255: 456}
RESERVED = (50, 129, 249, 250, 251, True, False)


@contextmanager
def journal(replies):
    """Yield (send, events); events lists every event byte the fake received."""
    events = []

    def fake(data, length):
        event = data[40]
        events.append(event)
        if event not in replies:
            raise AssertionError(f"unexpected event {event}")
        return replies[event]

    with patch.object(ds, "run_folder", return_value=Path("/tmp/example")):
        with ds.queue_journal(lambda: {"ccc_queue_journal": fake}) as record:
            yield (lambda event: record(event, 3, 0, 0, 0, 2)), events


class RetainedProtocolTests(unittest.TestCase):
    def assert_rejected(self, send, events, event):
        before = list(events)
        with self.assertRaises(ValueError):
            send(event)
        self.assertEqual(events, before)

    def test_retained_sequence_and_release(self):
        with journal(RETAINED) as (send, events):
            self.assertEqual(send(0), 123)
            self.assertEqual(events, [249, 250])
            self.assertEqual(send(1), 456)
            self.assertEqual(send(255), 456)
            self.assertEqual(events, [249, 250, 129])
        self.assertEqual(events, [249, 250, 129, 251])

    def test_release_survives_body_error(self):
        with self.assertRaisesRegex(ValueError, "^body failed$"):
            with journal(RETAINED) as (send, events):
                self.assertEqual(send(0), 123)
                raise ValueError("body failed")
        self.assertEqual(events, [249, 250, 251])

    def test_legacy_sequence_has_no_release(self):
        with journal(LEGACY) as (send, events):
            self.assertEqual(send(0), 123)
            self.assertEqual(send(1), 456)
            self.assertEqual(send(255), 456)
        self.assertEqual(events, [249, 0, 1, 255])

    def test_legacy_body_error_has_no_release(self):
        with self.assertRaisesRegex(ValueError, "^body failed$"):
            with journal(LEGACY) as (send, events):
                self.assertEqual(send(0), 123)
                raise ValueError("body failed")
        self.assertEqual(events, [249, 0])

    def test_invalid_first_event_sends_nothing(self):
        for event in (*RESERVED, 1, 255):
            with self.subTest(event=event):
                with journal(RETAINED) as (send, events):
                    self.assert_rejected(send, events, event)
                self.assertEqual(events, [])

    def test_reserved_event_after_create_sends_nothing(self):
        for event in RESERVED:
            with self.subTest(event=event):
                with journal(RETAINED) as (send, events):
                    self.assertEqual(send(0), 123)
                    self.assert_rejected(send, events, event)
                self.assertEqual(events, [249, 250, 251])

    def test_duplicate_create_sends_nothing(self):
        cases = ((RETAINED, [249, 250, 251]), (LEGACY, [249, 0]))
        for replies, expected in cases:
            with self.subTest(expected=expected):
                with journal(replies) as (send, events):
                    self.assertEqual(send(0), 123)
                    self.assert_rejected(send, events, 0)
                self.assertEqual(events, expected)

    def test_float_probe_is_rejected_before_create(self):
        for probe in (659.0, -1.0):
            with self.subTest(probe=probe):
                replies = {**RETAINED, **LEGACY, 249: probe}
                with journal(replies) as (send, events):
                    with self.assertRaises(ValueError):
                        send(0)
                    self.assertEqual(events, [249])
                self.assertEqual(events, [249])

    def test_failed_create_blocks_later_sends_and_release(self):
        cases = (
            ({**RETAINED, 250: -1}, [249, 250]),
            ({**LEGACY, 0: -1}, [249, 0]),
        )
        for replies, expected in cases:
            with self.subTest(expected=expected):
                with journal(replies) as (send, events):
                    self.assertEqual(send(0), -1)
                    self.assertEqual(events, expected)
                    for event in (1, 255, 0):
                        self.assert_rejected(send, events, event)
                self.assertEqual(events, expected)


if __name__ == "__main__":
    unittest.main()
