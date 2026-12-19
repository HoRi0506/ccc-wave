"""ccc_jsonl_ends wiring: validation, fallback and decode equivalence."""

import ctypes
import types
import unittest
from unittest import mock

import jsonl_lines
import native_metrics
import response_decode

MIB = 1024 * 1024
EXPORT = jsonl_lines.EXPORT
SIGNATURE = [ctypes.c_char_p, ctypes.c_int64,
             ctypes.POINTER(ctypes.c_uint32), ctypes.c_int64]
_DEFAULT = object()


def _payload(size, terminated=True, fill=b"a"):
    data = bytearray(fill * size)
    for position in (size // 4, size // 2, 3 * size // 4):
        data[position] = 10
    data[-1] = 10 if terminated else fill[0]
    return bytes(data)


def _reference(raw):
    ends, position = [], raw.find(b"\n")
    while position != -1:
        ends.append(position)
        position = raw.find(b"\n", position + 1)
    if not raw.endswith(b"\n"):
        ends.append(len(raw))
    return ends


def _expected(raw):
    return [(len(line), line[:3]) for line in raw.splitlines()]


class FakeEnds:
    def __init__(self, offsets=None, count=None, error=None,
                 argtypes=_DEFAULT, restype=ctypes.c_int64):
        self.argtypes = list(SIGNATURE) if argtypes is _DEFAULT else argtypes
        self.restype = restype
        self.offsets, self.count, self.error = offsets, count, error
        self.calls = []

    def __call__(self, raw, size, ends, capacity):
        self.calls.append((raw, size, capacity))
        if self.error is not None:
            raise self.error
        offsets = _reference(raw) if self.offsets is None else self.offsets(raw)
        for index, value in enumerate(offsets[:capacity]):
            ends[index] = value
        return len(offsets) if self.count is None else self.count


class Decoder:
    def __init__(self, error=None):
        self.calls, self.error = 0, error

    def __call__(self, line):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return (len(line), line[:3])


def _patched(table):
    return mock.patch.object(native_metrics, "_load", return_value=table)


class JsonlLinesTest(unittest.TestCase):
    def _run(self, raw, table, native):
        decoder = Decoder()
        spy = mock.Mock(wraps=jsonl_lines.decode_ends)
        with _patched(table), mock.patch.object(jsonl_lines, "decode_ends", spy):
            result = response_decode.decode(raw, decoder, lines=True)
        self.assertEqual(result, _expected(raw))
        self.assertEqual(decoder.calls, len(result))
        self.assertEqual(spy.call_count, 1 if native else 0)
        return result

    def test_native_path_matches_splitlines(self):
        for terminated in (True, False):
            with self.subTest(terminated=terminated):
                raw = _payload(MIB, terminated)
                fake = FakeEnds()
                self._run(raw, {EXPORT: fake}, native=True)
                self.assertEqual(len(fake.calls), 1)
                self.assertIs(fake.calls[0][0], raw)
                self.assertEqual(fake.calls[0][1:], (len(raw), jsonl_lines.CAPACITY))
                with _patched({EXPORT: FakeEnds()}):
                    self.assertEqual(jsonl_lines.line_ends(raw), _reference(raw))

    def test_embedded_nul_uses_native(self):
        raw = _payload(MIB, fill=b"\x00")
        fake = FakeEnds()
        self._run(raw, {EXPORT: fake}, native=True)
        self.assertIs(fake.calls[0][0], raw)

    def test_carriage_return_falls_back_before_native(self):
        crlf = _payload(MIB).replace(b"\n", b"\r\n", 1)
        lone = bytearray(_payload(MIB))
        lone[7] = 13
        for raw in (crlf, bytes(lone)):
            fake = FakeEnds()
            self._run(raw, {EXPORT: fake}, native=False)
            self.assertEqual(fake.calls, [])

    def test_malformed_offsets_fall_back(self):
        term, unterm = _payload(MIB), _payload(MIB, terminated=False)
        ref = _reference
        cases = [
            (term, FakeEnds(offsets=lambda r: ref(r)[1:])),
            (term, FakeEnds(offsets=lambda r: [ref(r)[0]] * 2 + ref(r)[2:])),
            (term, FakeEnds(offsets=lambda r: [ref(r)[0] - 1] + ref(r)[1:])),
            (term, FakeEnds(offsets=lambda r: ref(r)[::-1])),
            (term, FakeEnds(offsets=lambda r: ref(r) + [len(r)])),
            (unterm, FakeEnds(offsets=lambda r: ref(r)[:-1] + [len(r) - 1])),
            (unterm, FakeEnds(offsets=lambda r: ref(r)[:-1])),
            (term, FakeEnds(count=0)),
            (term, FakeEnds(count=-1)),
            (term, FakeEnds(count=3)),
            (term, FakeEnds(count=jsonl_lines.CAPACITY + 1)),
            (term, FakeEnds(count=True)),
            (term, FakeEnds(count=4.0)),
        ]
        for index, (raw, fake) in enumerate(cases):
            with self.subTest(case=index):
                self._run(raw, {EXPORT: fake}, native=False)
                self.assertEqual(len(fake.calls), 1)

    def test_bad_signature_never_called(self):
        bad_argtypes = [
            [ctypes.c_char_p, ctypes.c_int64,
             ctypes.POINTER(ctypes.c_int64), ctypes.c_int64],
            [ctypes.c_void_p, ctypes.c_int64,
             ctypes.POINTER(ctypes.c_uint32), ctypes.c_int64],
            SIGNATURE[:3],
            None,
        ]
        fakes = [FakeEnds(argtypes=argtypes) for argtypes in bad_argtypes]
        fakes += [FakeEnds(restype=ctypes.c_int32), FakeEnds(restype=None)]
        for index, fake in enumerate(fakes):
            with self.subTest(case=index):
                self._run(_payload(MIB), {EXPORT: fake}, native=False)
                self.assertEqual(fake.calls, [])

    def test_missing_or_failing_native_falls_back(self):
        failing = FakeEnds(error=OSError("boom"))
        for table in (None, {}, {EXPORT: None}, {EXPORT: failing}):
            with self.subTest(table=table):
                self._run(_payload(MIB), table, native=False)
        self.assertEqual(len(failing.calls), 1)

    def test_decoder_exception_raised_once(self):
        for error in (ValueError("bad"), StopIteration()):
            for table in ({EXPORT: FakeEnds()}, {}):
                with self.subTest(error=type(error), native=bool(table)):
                    decoder = Decoder(error)
                    with _patched(table), self.assertRaises(type(error)):
                        response_decode.decode(_payload(MIB), decoder, lines=True)
                    self.assertEqual(decoder.calls, 1)

    def test_threshold_bounds(self):
        cases = ((32767, False), (32768, True), (MIB - 1, True), (MIB, True),
                 (8 * MIB, True), (8 * MIB + 1, False))
        for size, native in cases:
            with self.subTest(size=size):
                fake = FakeEnds()
                self._run(_payload(size), {EXPORT: fake}, native)
                self.assertEqual(len(fake.calls), 1 if native else 0)

    def test_single_mode_untouched(self):
        raw, fake, decoder = _payload(MIB), FakeEnds(), Decoder()
        with _patched({EXPORT: fake}):
            result = response_decode.decode(raw, decoder)
        self.assertEqual(result, (len(raw), raw[:3]))
        self.assertEqual((fake.calls, decoder.calls), ([], 1))

    def test_scope_reuse_skips_native_and_decoder(self):
        raw, fake, decoder = _payload(MIB), FakeEnds(), Decoder()
        with _patched({EXPORT: fake}), response_decode.scope():
            first = response_decode.decode(raw, decoder, lines=True)
            second = response_decode.decode(raw, decoder, lines=True)
        self.assertIs(first, second)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(decoder.calls, len(first))
        with _patched({EXPORT: fake}), response_decode.scope():
            third = response_decode.decode(raw, decoder, lines=True)
        self.assertEqual(third, first)
        self.assertIsNot(third, first)
        self.assertEqual(len(fake.calls), 2)

    def test_valid_matches_splitlines(self):
        for size in range(1, 7):
            for mask in range(1 << size):
                raw = bytes(10 if mask & (1 << i) else 97 for i in range(size))
                lines, ends, start = raw.splitlines(), [], 0
                for line in lines:
                    ends.append(start + len(line))
                    start += len(line) + 1
                candidates = (ends, ends[1:], ends[:-1], ends[:1] + ends[2:],
                              ends + [len(raw)], ends[:1] + ends,
                              [True] + ends[1:], [False] + ends[1:])
                for offsets in candidates:
                    with self.subTest(raw=raw, offsets=offsets):
                        expected = offsets == ends and all(
                            type(end) is int for end in offsets)
                        self.assertEqual(jsonl_lines._valid(raw, offsets), expected)
                        if expected:
                            self.assertEqual(
                                jsonl_lines.decode_ends(raw, bytes, offsets), lines)

    def test_empty_validation_and_public_rejection(self):
        self.assertFalse(jsonl_lines._valid(b"", []))
        self.assertTrue(jsonl_lines._valid(b"", [0]))
        fake = FakeEnds()
        with _patched({EXPORT: fake}):
            for raw in (b"", b"\r" * MIB):
                self.assertIsNone(jsonl_lines.line_ends(raw))
        self.assertEqual(fake.calls, [])

    def test_bind_registers_exact_signature(self):
        export, functions = types.SimpleNamespace(), {}
        library = types.SimpleNamespace(ccc_jsonl_ends=export)
        jsonl_lines.bind(library, functions, ctypes)
        self.assertIs(functions[EXPORT], export)
        self.assertEqual(list(export.argtypes), SIGNATURE)
        self.assertIs(export.restype, ctypes.c_int64)
        functions = {}
        jsonl_lines.bind(types.SimpleNamespace(), functions, ctypes)
        self.assertEqual(functions, {})

    def test_bind_failure_leaves_export_absent(self):
        functions = {EXPORT: "stale"}
        library = types.SimpleNamespace(ccc_jsonl_ends=object())
        native_metrics._bind_module("jsonl_lines", EXPORT, library, functions)
        self.assertNotIn(EXPORT, functions)


if __name__ == "__main__":
    unittest.main()
