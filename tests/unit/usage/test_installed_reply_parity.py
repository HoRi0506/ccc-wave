"""Unit checks for tests/installed/installed_reply_parity.py (Python 3.9)."""

import contextlib
import importlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[3]
INSTALLED = REPO_ROOT / "tests" / "installed"


def load_parity():
    previous = list(sys.path)
    sys.path.insert(0, str(INSTALLED))
    try:
        return importlib.import_module("installed_reply_parity")
    finally:
        sys.path[:] = previous


parity = load_parity()
DEFAULT_SOURCE = parity.SOURCE_DIR


def body(total, reasoning, messages):
    return parity.body_oracle(total, reasoning, messages)


def diagnostic(tags, tags_length, uuid, uuid_length):
    if type(tags) is not bytes or tags_length != len(tags) or uuid_length != len(uuid):
        return 99
    return parity.diagnostic_oracle(tags, uuid)


def boolish(total, reasoning, messages):
    result = body(total, reasoning, messages)
    return False if result == 0 else result


class Code(int):
    pass


def subclassed(tags, tags_length, uuid, uuid_length):
    return Code(diagnostic(tags, tags_length, uuid, uuid_length))


def drifted(tags, tags_length, uuid, uuid_length):
    result = diagnostic(tags, tags_length, uuid, uuid_length)
    return 7 if result == -1 else result


def always_error(total, reasoning, messages):
    return -1


def raising(*arguments):
    raise ValueError("secret-payload")


class FakeMetrics:
    def __init__(self, loaded):
        self.loaded = loaded

    def _load(self):
        return self.loaded


def native(**overrides):
    mapping = {parity.BODY_FUNCTION: body, parity.DIAGNOSTIC_FUNCTION: diagnostic,
               "ccc_other": len}
    mapping.update(overrides)
    return mapping


class InstalledReplyParityTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="reply-parity-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.source = root / "repo" / "wave" / "usage"
        self.scripts = root / "scripts"
        self.installed = self.scripts / "wave"
        for directory in (self.source, self.installed):
            directory.mkdir(parents=True)
            for name in parity.MIRRORED_FILES:
                (directory / name).write_bytes(b"shared " + name.encode("ascii") + b"\n")
        patcher = mock.patch.object(parity, "SOURCE_DIR", self.source)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_verify(self, mapping):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            parity.verify(self.scripts, FakeMetrics(mapping))
        return output.getvalue()

    def expect_failure(self, loaded, fragment, secret=None):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(RuntimeError) as caught:
                parity.verify(self.scripts, FakeMetrics(loaded))
        message = str(caught.exception)
        self.assertIn(fragment, message)
        self.assertNotIn("PASS", output.getvalue())
        if secret is not None:
            self.assertNotIn(secret, message)

    def test_success_prints_pass(self):
        self.assertEqual(self.run_verify(native()), "PASS: installed reply parity\n")

    def test_default_source_dir_is_repository_wave_usage(self):
        self.assertEqual(DEFAULT_SOURCE, REPO_ROOT / "wave" / "usage")

    def test_sys_path_restored_after_import(self):
        before = list(sys.path)
        load_parity()
        self.assertEqual(sys.path, before)

    def test_missing_installed_file_fails(self):
        (self.installed / "reply_body.py").unlink()
        self.expect_failure(native(), "missing installed file: reply_body.py")

    def test_missing_source_file_fails(self):
        (self.source / "response_decode.py").unlink()
        self.expect_failure(native(), "missing source file: response_decode.py")

    def test_tampered_file_fails_without_content(self):
        (self.installed / "response_decode.py").write_bytes(b"secret-tamper")
        self.expect_failure(native(), "differs from source: response_decode.py",
                            secret="secret-tamper")

    def test_non_dict_load_fails(self):
        self.expect_failure([body, diagnostic], "did not load a dictionary")

    def test_missing_function_fails(self):
        for name in (parity.BODY_FUNCTION, parity.DIAGNOSTIC_FUNCTION):
            mapping = native()
            del mapping[name]
            with self.subTest(name=name):
                self.expect_failure(mapping, "native function missing: " + name)

    def test_non_callable_function_fails(self):
        self.expect_failure(native(ccc_reply_diagnostic=7),
                            "native function not callable: ccc_reply_diagnostic")

    def test_bool_result_fails(self):
        self.expect_failure(native(ccc_reply_body=boolish), "non-int result")

    def test_int_subclass_result_fails(self):
        self.expect_failure(native(ccc_reply_diagnostic=subclassed), "non-int result")

    def test_wrong_diagnostic_result_fails(self):
        self.expect_failure(native(ccc_reply_diagnostic=drifted),
                            "ccc_reply_diagnostic mismatch at case")

    def test_constant_error_result_fails(self):
        self.expect_failure(native(ccc_reply_body=always_error),
                            "ccc_reply_body mismatch at case")

    def test_raised_error_fails_without_content(self):
        self.expect_failure(native(ccc_reply_body=raising), "raised ValueError",
                            secret="secret-payload")

    def test_oracle_disagreement_fails(self):
        with mock.patch.object(parity, "diagnostic_oracle", lambda tags, uuid: 0):
            self.expect_failure(native(ccc_reply_diagnostic=lambda *arguments: 0),
                                "oracle disagrees")

    def test_oracle_matches_documented_codes(self):
        self.assertEqual(parity.body_oracle(61, 60, 1), 0)
        self.assertEqual(parity.body_oracle(61, 59, 2), 5)
        self.assertEqual(parity.body_oracle(61, 61, 0), 4)
        self.assertEqual(parity.body_oracle(61, 10, 1), 3)
        self.assertEqual(parity.body_oracle(8190, 8189, 1), -1)
        self.assertEqual(parity.body_oracle(8189, parity.I64_MAX, 1), -1)
        oracle = parity.diagnostic_oracle
        self.assertEqual(oracle(b"", b""), -1)
        self.assertEqual(oracle(bytes([1, 2, 8]), b""), -1)
        self.assertEqual(oracle(bytes([1, 2]), b""), 1)
        self.assertEqual(oracle(bytes([1, 6, 3]), parity.LOWER_UUID), 1)
        self.assertEqual(oracle(bytes([0, 2, 4]), b""), 1)
        self.assertEqual(oracle(bytes([1, 2, 4]), b""), 2)
        self.assertEqual(oracle(bytes([1, 2, 7, 4]), b""), 2)
        self.assertEqual(oracle(bytes([1, 2, 7, 3]), b""), 3)
        self.assertEqual(oracle(bytes([1, 2, 3]), b""), 4)
        self.assertEqual(oracle(bytes([1, 2, 5, 3]), b""), 4)
        self.assertEqual(oracle(bytes([1, 2, 6, 6, 3]), b""), 5)
        self.assertEqual(oracle(bytes([1, 2, 6, 3]), b""), 6)
        self.assertEqual(oracle(bytes([1, 2, 6, 3]), parity.UPPER_UUID), 7)
        self.assertEqual(oracle(bytes([1, 2, 6, 3]), parity.LOWER_HEX), 7)
        self.assertEqual(oracle(bytes([1, 2, 6, 3]), parity.LOWER_HEX[:31]), -1)

    def test_cases_cover_boundaries_and_codes(self):
        lengths = {len(tags) for tags, _, _ in parity.diagnostic_cases()}
        self.assertTrue({0, 1, 2, 3, 63, 64, 8192, 8193} <= lengths)
        codes = {expected for _, _, expected in parity.diagnostic_cases()}
        self.assertEqual(codes, {-1, 1, 2, 3, 4, 5, 6, 7})
        totals = {row[0] for row in parity.body_cases()}
        self.assertTrue({60, 61, 8189, 8190} <= totals)
        self.assertEqual({row[3] for row in parity.body_cases()}, {-1, 0, 3, 4, 5})


if __name__ == "__main__":
    unittest.main()
