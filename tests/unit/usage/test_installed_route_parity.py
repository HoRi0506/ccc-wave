"""Exercise route checks with injected current and prior native bindings."""

from contextlib import redirect_stdout
import ctypes
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


HELPER = Path(__file__).resolve().parents[2] / "installed/installed_route_parity.py"
SPEC = importlib.util.spec_from_file_location("installed_route_parity_under_test", HELPER)
PARITY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PARITY)


class InstalledRouteParityTests(unittest.TestCase):
    def setUp(self):
        self.original = {name: self._function() for name in PARITY.TARGETS}
        self.original["unrelated"] = object()
        self.native = SimpleNamespace(_functions=self.original)
        self.native._load = mock.Mock(side_effect=lambda: self.native._functions)
        self.saved = self.native._functions
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.scripts = root / "scripts"
        (self.scripts / "wave").mkdir(parents=True)
        self.source = root / "turn_positions.py"
        self.source.write_bytes(b"# source\n")
        self.installed = self.scripts / "wave/turn_positions.py"
        self.installed.write_bytes(self.source.read_bytes())
        self.turn_mode = "normal"
        self.phase_mode = "normal"
        self.jsonl_effect = None

    @staticmethod
    def _function():
        def function(*args, **kwargs):
            return 0
        function.argtypes = (ctypes.c_char_p, ctypes.c_int64)
        function.restype = ctypes.c_int64
        return function

    @staticmethod
    def _build_frames(length, messages):
        frames = [{"type": "other"} for _ in range(length)]
        for index, phase in messages:
            frames[index] = {
                "type": "item.completed",
                "item": {"type": "agent_message", "phase": phase},
            }
        return frames

    def _inspect(self, expected_keys):
        mapping = self.native._functions
        self.assertEqual(set(mapping), expected_keys)
        for name in expected_keys:
            if name in PARITY.TARGETS:
                self.assertIsNot(mapping[name], self.expected[name])
                self.assertIs(mapping[name].argtypes, self.expected[name].argtypes)
                self.assertIs(mapping[name].restype, self.expected[name].restype)
            else:
                self.assertIs(mapping[name], self.expected[name])
        return mapping

    def _turns(self, frames):
        mapping = self._inspect(set(self.expected))
        self.assertIs(type(frames), list)
        self.turn_count += 1
        selected = ("ccc_turn_positions" if "ccc_turn_positions" in self.expected
                    and len(frames) >= 1024 else "ccc_turn_index")
        if self.turn_mode == "raise":
            raise RuntimeError("turn failed")
        if self.turn_mode == "wrong":
            selected = "ccc_message_phase"
        if self.turn_mode != "skip":
            mapping[selected](frames)
        if self.turn_mode == "duplicate":
            mapping[selected](frames)
        actual = [frame for frame in frames if frame["type"] == "turn.completed"]
        if self.turn_mode == "reverse":
            return actual[::-1]
        if self.turn_mode == "copy":
            return [dict(frame) for frame in actual]
        if self.turn_mode == "missing":
            return actual[:-1]
        if self.turn_mode == "mutate":
            frames.reverse()
        return actual

    def _phases(self, frames, legacy):
        expected_keys = set(self.expected)
        if self.phase_count == 1:
            expected_keys.remove("ccc_phase_keep")
        mapping = self._inspect(expected_keys)
        selected = "ccc_phase_keep" if self.phase_count == 0 else "ccc_message_phase"
        self.phase_count += 1
        messages = [frame for frame in frames if frame["type"] == "item.completed"]
        self.assertEqual(len(frames), 1280)
        self.assertEqual(len(messages), 256)
        self.assertEqual(sum(frame["item"]["phase"] == "commentary" for frame in messages), 255)
        if self.phase_mode == "raise":
            raise RuntimeError("phase failed")
        if self.phase_mode == "legacy":
            return legacy(frames)
        if self.phase_mode == "wrong":
            selected = "ccc_turn_index"
        if self.phase_mode != "skip":
            mapping[selected](frames)
        if self.phase_mode == "duplicate":
            mapping[selected](frames)
        actual = [frame for frame in frames if frame.get("item", {}).get("phase") != "commentary"]
        if self.phase_mode == "reverse":
            return actual[::-1]
        if self.phase_mode == "copy":
            return [dict(frame) for frame in actual]
        if self.phase_mode == "missing":
            return actual[:-1]
        return actual

    def _run(self, functions=None, label="current"):
        supplied = self.original if functions is None else functions
        self.expected = dict(supplied)
        original_snapshot = dict(self.original)
        self.turn_count = self.phase_count = 0
        modules = {
            "event_summary": SimpleNamespace(_native_turns=self._turns),
            "message_phase": SimpleNamespace(select_messages=self._phases),
        }
        output = io.StringIO()
        jsonl = mock.patch.object(PARITY.installed_jsonl_parity, "verify",
                                  side_effect=self.jsonl_effect)
        try:
            with mock.patch.dict(sys.modules, modules), mock.patch.object(PARITY, "SOURCE", self.source):
                with jsonl as verify, redirect_stdout(output):
                    try:
                        PARITY.verify(self.scripts, self.native, self._build_frames,
                                      functions=functions, label=label)
                    except Exception:
                        if self.jsonl_effect is None:
                            verify.assert_not_called()
                        raise
                    verify.assert_called_once_with(self.native, self.expected, label)
                    self.assertIsNot(verify.call_args[0][1], supplied)
        finally:
            self.assertIs(self.native._functions, self.saved)
            self.assertEqual(supplied, self.expected)
            self.assertEqual(self.original, original_snapshot)
        return output.getvalue()

    def test_current_routes_and_restoration(self):
        self.assertEqual(self._run(), "PASS: installed route parity current\n")
        self.assertEqual((self.turn_count, self.phase_count), (9, 2))
        self.native._load.assert_called_once_with()

    def test_both_prior_routes_and_restoration(self):
        for version in (70, 71):
            with self.subTest(version=version):
                prior = {name: function for name, function in self.original.items()
                         if name != "ccc_turn_positions"}
                prior["prior_marker"] = object()
                label = "prior {}".format(version)
                self.assertEqual(self._run(prior, label), "PASS: installed route parity " + label + "\n")
                self.assertEqual((self.turn_count, self.phase_count), (9, 2))
                self.assertNotIn("ccc_turn_positions", prior)
        self.native._load.assert_not_called()

    def test_jsonl_failure_propagates_after_route_checks(self):
        def fail(native, functions, label):
            self.assertEqual((self.turn_count, self.phase_count), (9, 2))
            self.assertIs(self.native._functions, self.saved)
            raise RuntimeError("jsonl failed")
        self.jsonl_effect = fail
        with self.assertRaisesRegex(RuntimeError, "jsonl failed"):
            self._run()

    def test_source_mismatch_and_missing_source(self):
        self.installed.write_bytes(b"different\n")
        with self.assertRaisesRegex(RuntimeError, "source differs"):
            self._run()
        self.installed.unlink()
        with self.assertRaisesRegex(RuntimeError, "source unavailable"):
            self._run()
        self.native._load.assert_not_called()

    def test_missing_and_noncallable_current_functions(self):
        for name in PARITY.TARGETS:
            for missing in (True, False):
                with self.subTest(name=name, missing=missing):
                    function = self.original[name]
                    try:
                        if missing:
                            del self.original[name]
                        else:
                            self.original[name] = None
                        with self.assertRaises(RuntimeError):
                            self._run()
                    finally:
                        self.original[name] = function

    def test_missing_prior_functions(self):
        for name in PARITY.TARGETS[1:]:
            with self.subTest(name=name):
                prior = {key: value for key, value in self.original.items()
                         if key not in ("ccc_turn_positions", name)}
                with self.assertRaisesRegex(RuntimeError, "required native function missing"):
                    self._run(prior, "prior")

    def test_invalid_bindings_and_signature(self):
        self.native._load.side_effect = lambda: None
        with self.assertRaisesRegex(RuntimeError, "bindings must be a dictionary"):
            self._run()
        self.native._load.side_effect = lambda: self.native._functions
        del self.original["ccc_turn_index"].argtypes
        with self.assertRaisesRegex(RuntimeError, "native signature missing"):
            self._run()

    def test_bad_turn_results_counts_and_restoration(self):
        for mode in ("reverse", "copy", "missing", "mutate", "wrong", "skip", "duplicate", "raise"):
            with self.subTest(mode=mode):
                self.turn_mode = mode
                with self.assertRaises(RuntimeError):
                    self._run()

    def test_bad_phase_results_counts_legacy_and_restoration(self):
        for mode in ("reverse", "copy", "missing", "wrong", "skip", "duplicate", "raise", "legacy"):
            with self.subTest(mode=mode):
                self.phase_mode = mode
                with self.assertRaises(RuntimeError):
                    self._run()


if __name__ == "__main__":
    unittest.main()
