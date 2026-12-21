from contextlib import contextmanager
import copy
import importlib.util
from pathlib import Path
import sys
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest import mock


def valid_brief(value):
    return (isinstance(value, str) and 1 <= len(value) <= 48 and value == value.strip()
            and all(char.isalpha() or char == " " for char in value))


@contextmanager
def fake_wire(live):
    saved = live.data["pulse"]
    live.data["pulse"] = copy.deepcopy(saved)
    try:
        yield
    finally:
        live.data["pulse"] = saved


def load_module():
    """Load the source with its collaborators replaced by contract stubs."""
    stubs = {name: ModuleType(name) for name in ("frame_transport", "public_labels", "pulse")}
    stubs["frame_transport"].publish = lambda live: None
    stubs["public_labels"].valid_brief = valid_brief
    stubs["pulse"].wire = fake_wire
    spec = None
    for parent in Path(__file__).resolve().parents:
        source = parent / "wave" / "dashboard" / "wait_display.py"
        if source.is_file():
            spec = importlib.util.spec_from_file_location("wait_display", source)
            break
    if spec is None:
        spec = importlib.util.find_spec("wait_display")
    if spec is None:
        raise ImportError("wait_display source not found")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


wait_display = load_module()


def make_peers(briefs, locale="en"):
    data = {"pulse": {"locale": locale, "briefs": briefs}, "calls": [1], "rows": ["row"]}
    live = SimpleNamespace(socket=object(), supports_pulse=6, supports_briefs=True, data=data)
    return SimpleNamespace(lock=threading.Lock(), live=live)


def current(peers):
    return peers.live.data["pulse"]["briefs"]


class WaitDisplayTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(wait_display.frame_transport, "publish")
        self.publish = patcher.start()
        self.addCleanup(patcher.stop)

    def test_publishes_under_lock_and_restores(self):
        peers = make_peers(["Build docs", "Run tests"])
        before = copy.deepcopy(peers.live.data)
        seen = []
        self.publish.side_effect = lambda live: seen.append(
            (peers.lock.locked(), list(live.data["pulse"]["briefs"])))
        with wait_display.show(peers, 2, "memory"):
            self.assertFalse(peers.lock.locked())
            self.assertEqual(current(peers), ["Build docs", "Waiting for memory Run tests"])
            self.assertEqual(len(seen), 1)
        self.assertFalse(peers.lock.locked())
        self.assertEqual(peers.live.data, before)
        self.assertEqual(seen, [
            (True, ["Build docs", "Waiting for memory Run tests"]),
            (True, ["Build docs", "Run tests"]),
        ])

    def test_publish_runs_inside_wire(self):
        peers = make_peers(["Work"])
        events = []

        @contextmanager
        def wire(live):
            events.append("enter")
            try:
                yield
            finally:
                events.append("exit")

        self.publish.side_effect = lambda live: events.append("publish")
        with mock.patch.object(wait_display, "wire", wire):
            with wait_display.show(peers, 1, "slot"):
                pass
        self.assertEqual(events, ["enter", "publish", "exit"] * 2)

    def test_every_label_is_valid_and_bounded(self):
        for reason in ("memory", "slot"):
            labels = set()
            for locale in ("ko", "en", "ja"):
                with self.subTest(reason=reason, locale=locale):
                    peers = make_peers([None, "a" * 48], locale)
                    with wait_display.show(peers, 1, reason):
                        prefix = current(peers)[0]
                        self.assertTrue(valid_brief(prefix))
                        labels.add(prefix)
                    with wait_display.show(peers, 2, reason):
                        text = current(peers)[1]
                        self.assertEqual(len(text), 48)
                        self.assertTrue(valid_brief(text))
                        self.assertEqual(text, prefix + " " + "a" * (47 - len(prefix)))
                    self.assertEqual(current(peers), [None, "a" * 48])
            self.assertEqual(len(labels), 3)

    def test_truncation_does_not_leave_trailing_space(self):
        # The prefix and its separator use 19 characters, so the cut lands on a space.
        peers = make_peers(["a" * 28 + " tail"])
        with wait_display.show(peers, 1, "memory"):
            self.assertEqual(current(peers)[0], "Waiting for memory " + "a" * 28)

    def test_invalid_brief_is_not_exposed_but_is_restored(self):
        for brief in ("", "/Users/name", "me@example"):
            with self.subTest(brief=brief):
                peers = make_peers([brief])
                with wait_display.show(peers, 1, "slot"):
                    self.assertEqual(current(peers), ["Waiting for slot"])
                self.assertEqual(current(peers), [brief])

    def test_unsupported_live_is_noop(self):
        for name, value in (("socket", None), ("supports_pulse", 5),
                            ("supports_pulse", 7), ("supports_briefs", False),
                            ("data", None), ("data", {}), ("data", {"pulse": None})):
            with self.subTest(name=name, value=value):
                peers = make_peers(["Work"])
                setattr(peers.live, name, value)
                before = copy.deepcopy(peers.live.data)
                with wait_display.show(peers, 1, "memory"):
                    self.assertEqual(peers.live.data, before)
        peers = SimpleNamespace(lock=threading.Lock(), live=None)
        with wait_display.show(peers, 1, "memory"):
            pass
        self.publish.assert_not_called()

    def test_invalid_briefs_lane_or_locale_is_noop(self):
        cases = [(None, 1, "en"), (("Work",), 1, "en"), ([], 1, "en"), (["Work", 3], 1, "en"),
                 (["Work"], 0, "en"), (["Work"], -1, "en"), (["Work"], 2, "en"),
                 (["Work"], True, "en"), (["Work"], None, "en"),
                 (["Work"], 1, "fr"), (["Work"], 1, None)]
        for briefs, lane, locale in cases:
            with self.subTest(briefs=briefs, lane=lane, locale=locale):
                peers = make_peers(briefs, locale)
                before = copy.deepcopy(peers.live.data)
                with wait_display.show(peers, lane, "memory"):
                    self.assertEqual(peers.live.data, before)
        self.publish.assert_not_called()

    def test_unknown_reason_is_rejected(self):
        peers = make_peers(["Work"])
        with self.assertRaises(ValueError):
            with wait_display.show(peers, 1, "network"):
                self.fail("body must not run")
        self.assertEqual(current(peers), ["Work"])
        self.publish.assert_not_called()

    def test_send_errors_do_not_stop_body_or_restore(self):
        for error in (OSError("/private/path"), ValueError("/private/path")):
            with self.subTest(error=type(error).__name__):
                self.publish.reset_mock()
                self.publish.side_effect = error
                peers = make_peers(["Work"])
                ran = False
                with self.assertLogs(wait_display._LOG, "DEBUG") as logs:
                    with wait_display.show(peers, 1, "memory"):
                        ran = True
                self.assertTrue(ran)
                self.assertEqual(current(peers), ["Work"])
                self.assertFalse(peers.lock.locked())
                self.assertEqual(self.publish.call_count, 2)
                self.assertEqual(len(logs.output), 2)
                self.assertNotIn("/private/path", " ".join(logs.output))

    def test_unexpected_start_error_propagates_after_restore(self):
        self.publish.side_effect = [RuntimeError("bug"), None]
        peers = make_peers(["Work"])
        with self.assertRaises(RuntimeError):
            with wait_display.show(peers, 1, "memory"):
                self.fail("body must not run")
        self.assertEqual(current(peers), ["Work"])
        self.assertFalse(peers.lock.locked())

    def test_consumer_exception_passes_even_when_send_fails(self):
        for side_effect in (None, OSError("closed")):
            with self.subTest(side_effect=side_effect):
                self.publish.side_effect = side_effect
                peers = make_peers(["Work"])
                failure = OSError("consumer")
                with self.assertRaises(OSError) as caught:
                    with wait_display.show(peers, 1, "slot"):
                        raise failure
                self.assertIs(caught.exception, failure)
                self.assertEqual(current(peers), ["Work"])

    def test_concurrent_edits_are_kept(self):
        peers = make_peers(["First", "Second"])

        def edit(index, value):
            with peers.lock:
                current(peers)[index] = value

        with wait_display.show(peers, 1, "memory"):
            for args in ((0, "New first"), (1, "New second")):
                worker = threading.Thread(target=edit, args=args, daemon=True)
                worker.start()
                worker.join(5)
                self.assertFalse(worker.is_alive())
        self.assertEqual(current(peers), ["New first", "New second"])
        self.assertEqual(self.publish.call_count, 2)

    def test_replaced_or_shortened_list(self):
        peers = make_peers(["First", "Second"])
        with wait_display.show(peers, 2, "memory"):
            peers.live.data["pulse"]["briefs"] = ["Changed", current(peers)[1]]
        self.assertEqual(current(peers), ["Changed", "Second"])
        with wait_display.show(peers, 2, "memory"):
            peers.live.data["pulse"]["briefs"] = ["Only"]
        self.assertEqual(current(peers), ["Only"])

    def test_disconnect_restores_without_publishing(self):
        peers = make_peers(["Work"])
        with wait_display.show(peers, 1, "memory"):
            peers.live.socket = None
        self.assertEqual(current(peers), ["Work"])
        self.assertEqual(self.publish.call_count, 1)


if __name__ == "__main__":
    unittest.main()
