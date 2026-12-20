"""Offline fixtures for installed usage parity (Python 3.9)."""

from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


_previous_path = list(sys.path)
try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "installed"))
    import installed_usage_parity as parity
finally:
    sys.path[:] = _previous_path


_FILES = (
    "event_summary.py", "reply_patterns.py", "message_phase.py", "phase_filter.py",
)


def _turn(tags, length):
    if length < 1 or length > 8192 or any(tag not in (0, 1) for tag in tags):
        return -1
    found = 0
    count = 0
    for index, tag in enumerate(tags, 1):
        if tag == 1:
            count += 1
            found = index
    return found if count == 1 else 0


def _phase(tags, length):
    if length < 1 or length > 8192 or max(tags) > 3:
        return -1
    if tags == b"\x00" * length:
        return 0
    return length if tags == b"\x01" * (length - 1) + b"\x02" else -2


class InstalledUsageParityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="usage-parity-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "wave" / "usage"
        self.scripts = self.root / "installation" / "scripts"
        self.installed = self.scripts / "wave"
        self.source.mkdir(parents=True)
        self.installed.mkdir(parents=True)
        for name in _FILES:
            contents = b"\x00\xffprivate-parity-marker:" + name.encode("ascii")
            (self.source / name).write_bytes(contents)
            (self.installed / name).write_bytes(contents)
        location = self.root / "tests" / "installed" / "installed_usage_parity.py"
        patcher = mock.patch.object(parity, "__file__", str(location))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = []

    def metrics(self, replacements=None):
        functions = {"ccc_turn_index": _turn, "ccc_message_phase": _phase}
        if replacements is not None:
            functions.update(replacements)
        wrapped = {}
        for name, function in functions.items():
            def call(tags, length, name=name, function=function):
                self.assertIs(type(tags), bytes)
                self.assertIs(type(length), int)
                self.assertEqual(length, len(tags))
                self.calls.append((name, tags, length))
                return function(tags, length)
            wrapped[name] = call
        return SimpleNamespace(_load=lambda: wrapped)

    def runtime_failure(self, metrics, name):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(RuntimeError) as caught:
            parity.verify_runtime(metrics)
        self.assertIn(name, str(caught.exception))
        self.assertEqual(output.getvalue(), "")

    def test_matching_files_are_silent(self):
        output = io.StringIO()
        with redirect_stdout(output):
            parity.verify_files(self.scripts)
        self.assertEqual(output.getvalue(), "")

    def test_missing_files_identify_role_and_name(self):
        for role, directory in (("source", self.source), ("installed", self.installed)):
            for name in _FILES:
                with self.subTest(role=role, name=name):
                    path = directory / name
                    original = path.read_bytes()
                    path.unlink()
                    try:
                        with self.assertRaises(RuntimeError) as caught:
                            parity.verify_files(self.scripts)
                        message = str(caught.exception)
                        self.assertIn("missing " + role + " file", message)
                        self.assertIn(name, message)
                        self.assertNotIn("private-parity-marker", message)
                    finally:
                        path.write_bytes(original)

    def test_one_byte_changes_fail_without_printing_contents(self):
        for name in _FILES:
            with self.subTest(name=name):
                path = self.installed / name
                original = path.read_bytes()
                path.write_bytes(original[:-1] + bytes((original[-1] ^ 1,)))
                try:
                    output = io.StringIO()
                    with redirect_stdout(output), self.assertRaises(RuntimeError) as caught:
                        parity.verify_files(self.scripts)
                    message = str(caught.exception)
                    self.assertIn("byte mismatch", message)
                    self.assertIn(name, message)
                    self.assertNotIn("private-parity-marker", message)
                    self.assertEqual(output.getvalue(), "")
                finally:
                    path.write_bytes(original)

    def test_unreadable_file_fails(self):
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("denied")):
            with self.assertRaisesRegex(RuntimeError, "cannot read source file"):
                parity.verify_files(self.scripts)

    def test_native_success_and_exact_buffers(self):
        output = io.StringIO()
        with redirect_stdout(output):
            parity.verify_runtime(self.metrics())
        self.assertEqual(output.getvalue(), "PASS: installed usage parity\n")
        for name in ("ccc_turn_index", "ccc_message_phase"):
            calls = [(tags, length) for called, tags, length in self.calls if called == name]
            self.assertTrue({0, 1, 63, 64, 8192, 8193}.issubset(
                {length for tags, length in calls}))
            buffers = {tags for tags, length in calls}
            self.assertTrue({bytes((tag,)) for tag in range(256)}.issubset(buffers))
            for tags in (b"\x01\x01\x02", b"\x02\x00\x04", b"\x03\x00\x04"):
                self.assertIn(tags, buffers)

    def test_incorrect_native_returns_at_each_boundary(self):
        for name, function in (("ccc_turn_index", _turn), ("ccc_message_phase", _phase)):
            for boundary in (0, 1, 63, 64, 8192, 8193):
                with self.subTest(name=name, boundary=boundary):
                    def wrong(tags, length, function=function, boundary=boundary):
                        value = function(tags, length)
                        return value + 1 if length == boundary else value
                    self.runtime_failure(self.metrics({name: wrong}), name)

    def test_non_integer_returns_including_equal_bools_fail(self):
        anomalies = ((True, 1), (False, 0), (-1.0, -1), ("1", 1), (None, 0), (object(), -1))
        for name, function in (("ccc_turn_index", _turn), ("ccc_message_phase", _phase)):
            for bad, trigger in anomalies:
                with self.subTest(name=name, returned_type=type(bad).__name__):
                    def wrong(tags, length, function=function, bad=bad, trigger=trigger):
                        value = function(tags, length)
                        return bad if value == trigger else value
                    self.runtime_failure(self.metrics({name: wrong}), name)

    def test_invalid_tail_has_priority_over_earlier_rejection(self):
        for name, function in (("ccc_turn_index", _turn), ("ccc_message_phase", _phase)):
            with self.subTest(name=name):
                def wrong(tags, length, function=function):
                    if length == 3 and tags[0] == 3 and tags[-1] == 4:
                        return -2
                    return function(tags, length)
                self.runtime_failure(self.metrics({name: wrong}), name)

    def test_missing_or_non_callable_native_functions_fail(self):
        for name in ("ccc_turn_index", "ccc_message_phase"):
            for bad in (None, False, 0, object()):
                with self.subTest(name=name, returned_type=type(bad).__name__):
                    functions = {"ccc_turn_index": _turn, "ccc_message_phase": _phase}
                    functions[name] = bad
                    self.runtime_failure(SimpleNamespace(_load=lambda: functions), name)
            functions = {"ccc_turn_index": _turn, "ccc_message_phase": _phase}
            del functions[name]
            self.runtime_failure(SimpleNamespace(_load=lambda: functions), name)

    def test_invalid_loader_results_fail(self):
        for value in (None, False, [], (), 1):
            with self.subTest(returned_type=type(value).__name__):
                metrics = SimpleNamespace(_load=lambda value=value: value)
                self.runtime_failure(metrics, "dictionary")

    def test_native_exception_is_not_hidden(self):
        def fail(tags, length):
            raise RuntimeError("native sentinel")
        self.runtime_failure(self.metrics({"ccc_turn_index": fail}), "native sentinel")


if __name__ == "__main__":
    unittest.main()
