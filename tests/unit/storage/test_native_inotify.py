import ctypes
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import linux_inotify
import native_metrics


def event(mask=0, name=b""):
    return struct.pack("<iIII", 1, mask, 0, len(name)) + name


def malformed_cases():
    removal = event(0x0400)
    huge_name = struct.pack("<iIII", 1, 0, 0, 0xffffffff)
    return (
        (b"", "Empty inotify read"),
        (b"\0" * 15, "Truncated inotify header"),
        (event(0, b"name")[:-1], "Truncated inotify name"),
        (huge_name, "Truncated inotify name"),
        (removal + b"\0", "Truncated inotify header"),
        (removal + event(0, b"x")[:-1], "Truncated inotify name"),
        (huge_name + b"\0", "Truncated inotify name"),
        (b"\0" * 65535, "Truncated inotify header"),
    )


class NativeInotifyTests(unittest.TestCase):
    def assert_error(self, data, message):
        with self.assertRaises(ValueError) as caught:
            linux_inotify.removed(data)
        self.assertEqual(str(caught.exception), message)

    def test_missing_library_and_old_library_preserve_parser(self):
        mixed = event(0x0100, b"a\0b") + event(0x0400, b"\0x\0") + event()
        for functions in (None, {}, {"ccc_version": Mock(return_value=1)}):
            with self.subTest(functions=functions):
                with patch.object(native_metrics, "_load", return_value=functions):
                    self.assertIs(linux_inotify.removed(event()), False)
                    self.assertIs(linux_inotify.removed(event(0x00040000)), False)
                    self.assertIs(linux_inotify.removed(mixed), True)
                    for flag in (0x0400, 0x0800, 0x2000, 0x4000, 0x8000):
                        self.assertIs(linux_inotify.removed(event(flag)), True)
                    for data, message in malformed_cases():
                        self.assert_error(data, message)

    def test_new_export_receives_bytes_and_explicit_full_length(self):
        mixed = event(0x0100, b"a\0b") + event(0x0400, b"\0x\0") + event()
        for data, code in ((event(), 0), (mixed, 1), (b"\0" * 65536, 0)):
            function = Mock(return_value=code)
            with self.subTest(length=len(data), code=code):
                with patch.object(native_metrics, "_load", return_value={
                    "ccc_inotify_removed": function,
                }):
                    self.assertIs(linux_inotify.removed(data), bool(code))
                function.assert_called_once_with(data, len(data))

    def test_native_error_codes_preserve_exact_legacy_errors(self):
        for data, message in malformed_cases():
            code = {
                "Empty inotify read": 2,
                "Truncated inotify header": 3,
                "Truncated inotify name": 4,
            }[message]
            function = Mock(return_value=code)
            with self.subTest(length=len(data), message=message):
                with patch.object(native_metrics, "_load", return_value={
                    "ccc_inotify_removed": function,
                }):
                    self.assert_error(data, message)
                function.assert_called_once_with(data, len(data))

    def test_bad_outputs_fall_back_for_valid_and_invalid_streams(self):
        for output in (None, True, False, 0.0, 1.0, "1", -1, 2, 3, 4, 5, 2 ** 64):
            with self.subTest(output=output):
                with patch.object(native_metrics, "_load", return_value={
                    "ccc_inotify_removed": Mock(return_value=output),
                }):
                    self.assertIs(linux_inotify.removed(event()), False)
                    self.assertIs(linux_inotify.removed(event(0x0400)), True)
                    self.assert_error(event(0x0400) + b"\0", "Truncated inotify header")

    def test_loading_and_calling_exceptions_fall_back(self):
        for failure in (OSError("unavailable"), TypeError("arguments"), RuntimeError("failure")):
            with self.subTest(failure=failure):
                with patch.object(native_metrics, "_load", side_effect=failure):
                    self.assertIs(linux_inotify.removed(event(0x0400)), True)
                    self.assert_error(b"", "Empty inotify read")
                with patch.object(native_metrics, "_load", return_value={
                    "ccc_inotify_removed": Mock(side_effect=failure),
                }):
                    self.assertIs(linux_inotify.removed(event()), False)
                    self.assert_error(event(0, b"x")[:-1], "Truncated inotify name")

    def test_other_inputs_and_oversized_streams_bypass_native(self):
        class BytesSubclass(bytes):
            pass

        inputs = (
            bytearray(event(0x0400)),
            memoryview(event(0x0400)),
            BytesSubclass(event(0x0400)),
            b"\0" * 65536 + event(0x0400),
        )
        with patch.object(native_metrics, "_load") as load:
            for data in inputs:
                self.assertIs(linux_inotify.removed(data), True)
            for data in (bytearray(), memoryview(b""), BytesSubclass(), [], ""):
                self.assert_error(data, "Empty inotify read")
            self.assert_error(b"\0" * 65537, "Truncated inotify header")
            with self.assertRaises(TypeError):
                linux_inotify.removed(None)
            with self.assertRaises(TypeError):
                linux_inotify.removed("x" * 16)
            load.assert_not_called()

    def test_binding_is_optional_and_uses_counted_char_pointer(self):
        library = SimpleNamespace(**{
            name: Mock() for name in native_metrics._SCALAR_ARITY
        })
        library.ccc_sum = Mock()
        old_functions = native_metrics._bind(library)
        self.assertNotIn("ccc_inotify_removed", old_functions)
        self.assertIn("ccc_sum", old_functions)
        self.assertIn("ccc_cost", old_functions)
        library.ccc_inotify_removed = Mock(return_value=1)
        library.ccc_session_listing = Mock()
        new_functions = native_metrics._bind(library)
        function = new_functions["ccc_inotify_removed"]
        self.assertIs(function, library.ccc_inotify_removed)
        self.assertEqual(function.argtypes, [ctypes.c_char_p, ctypes.c_int64])
        self.assertIs(function.restype, ctypes.c_int64)
        self.assertEqual(library.ccc_session_listing.argtypes,
                         [ctypes.c_char_p] + [ctypes.c_int64] * 3)
        with patch.object(native_metrics, "_load", return_value=new_functions) as load:
            self.assertIsNone(native_metrics.call("ccc_inotify_removed", b"", 0))
            load.assert_not_called()
        function.assert_not_called()


if __name__ == "__main__":
    unittest.main()
