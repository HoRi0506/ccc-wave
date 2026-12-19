"""Medium JSONL native range: 32 KiB gates, owned capacity, overflow fallback."""

import ctypes
import unittest
from unittest import mock

import jsonl_lines
import native_metrics
import response_decode

MIB = 1024 * 1024
GATE = 32768
EXPORT = jsonl_lines.EXPORT
SIGNATURE = [ctypes.c_char_p, ctypes.c_int64,
             ctypes.POINTER(ctypes.c_uint32), ctypes.c_int64]


def _payload(size, rows=4, terminated=True):
    data = bytearray(b"a" * size)
    for index in range(1, rows + 1):
        data[index * size // rows - 1] = 10
    if not terminated:
        data[-1] = 97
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


class RustLikeEnds:
    """Mimics ccc_jsonl_ends: partial writes, -1 when rows exceed capacity."""

    def __init__(self, count=None):
        self.argtypes, self.restype = list(SIGNATURE), ctypes.c_int64
        self.count, self.calls = count, []

    def __call__(self, raw, size, ends, capacity):
        self.calls.append((raw, size, capacity, len(ends)))
        if not 1 <= capacity <= jsonl_lines.CAPACITY:
            return -1
        offsets = _reference(raw)
        for index, value in enumerate(offsets[:capacity]):
            ends[index] = value
        if self.count is not None:
            return self.count
        return -1 if len(offsets) > capacity else len(offsets)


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


class MediumJsonlTest(unittest.TestCase):
    def _run(self, raw, fake, native):
        decoder = Decoder()
        spy = mock.Mock(wraps=jsonl_lines.decode_ends)
        with _patched({EXPORT: fake}), \
                mock.patch.object(jsonl_lines, "decode_ends", spy):
            result = response_decode.decode(raw, decoder, lines=True)
        self.assertEqual(result, _expected(raw))
        self.assertEqual(decoder.calls, len(result))
        self.assertEqual(spy.call_count, 1 if native else 0)
        return result

    def test_capacity_for(self):
        cases = ((GATE, 16), (GATE + 1, 16), (GATE + 2047, 16),
                 (GATE + 2048, 17), (MIB - 1, 511), (MIB, jsonl_lines.CAPACITY),
                 (8 * MIB, jsonl_lines.CAPACITY))
        for size, capacity in cases:
            with self.subTest(size=size):
                self.assertEqual(jsonl_lines.capacity_for(size), capacity)

    def test_gate_bounds_and_owned_capacity(self):
        cases = ((GATE - 1, False), (GATE, True), (GATE + 1, True),
                 (MIB - 1, True), (MIB, True), (8 * MIB, True),
                 (8 * MIB + 1, False))
        for size, native in cases:
            with self.subTest(size=size):
                raw, fake = _payload(size), RustLikeEnds()
                self._run(raw, fake, native)
                if not native:
                    self.assertEqual(fake.calls, [])
                    continue
                capacity = jsonl_lines.capacity_for(size)
                self.assertEqual(len(fake.calls), 1)
                self.assertIs(fake.calls[0][0], raw)
                self.assertEqual(fake.calls[0][1:], (size, capacity, capacity))

    def test_observed_small_response_falls_back(self):
        raw, fake = _payload(10454), RustLikeEnds()
        self._run(raw, fake, native=False)
        self.assertEqual(fake.calls, [])
        with _patched({EXPORT: fake}):
            self.assertIsNone(jsonl_lines.line_ends(raw))

    def test_long_line_fixture_native(self):
        raw = b"".join(b"x" * 8192 + b"\n" for _ in range(4))
        fake = RustLikeEnds()
        self._run(raw, fake, native=True)
        self.assertEqual(fake.calls[0][2:], (16, 16))
        with _patched({EXPORT: RustLikeEnds()}):
            self.assertEqual(jsonl_lines.line_ends(raw), _reference(raw))

    def test_unterminated_medium_native(self):
        raw = _payload(GATE, terminated=False)
        self._run(raw, RustLikeEnds(), native=True)

    def test_rows_exceeding_capacity_fall_back(self):
        cases = ((GATE, 16, True), (GATE, 17, False), (GATE, 40, False),
                 (MIB - 1, 511, True), (MIB - 1, 512, False))
        for size, rows, native in cases:
            with self.subTest(size=size, rows=rows):
                fake = RustLikeEnds()
                result = self._run(_payload(size, rows), fake, native)
                self.assertEqual(len(result), rows)
                self.assertEqual(len(fake.calls), 1)

    def test_reported_count_beyond_buffer_falls_back(self):
        counts = (17, 511, jsonl_lines.CAPACITY, jsonl_lines.CAPACITY + 1)
        for count in counts:
            with self.subTest(count=count):
                fake = RustLikeEnds(count=count)
                self._run(_payload(GATE), fake, native=False)
                self.assertEqual(fake.calls[0][2:], (16, 16))

    def test_partial_full_buffer_rejected(self):
        fake = RustLikeEnds(count=16)
        self._run(_payload(GATE, rows=40), fake, native=False)
        self.assertEqual(len(fake.calls), 1)

    def test_medium_carriage_return_falls_back(self):
        raw, fake = _payload(GATE).replace(b"\n", b"\r\n", 1), RustLikeEnds()
        self._run(raw, fake, native=False)
        self.assertEqual(fake.calls, [])

    def test_medium_decoder_exception_raised_once(self):
        for rows in (4, 40):
            with self.subTest(rows=rows):
                decoder, fake = Decoder(ValueError("bad")), RustLikeEnds()
                with _patched({EXPORT: fake}), self.assertRaises(ValueError):
                    response_decode.decode(_payload(GATE, rows), decoder,
                                           lines=True)
                self.assertEqual(decoder.calls, 1)
                self.assertEqual(len(fake.calls), 1)

    def test_medium_scope_reuse(self):
        raw, fake, decoder = _payload(GATE), RustLikeEnds(), Decoder()
        with _patched({EXPORT: fake}), response_decode.scope():
            first = response_decode.decode(raw, decoder, lines=True)
            second = response_decode.decode(raw, decoder, lines=True)
        self.assertIs(first, second)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(decoder.calls, len(first))

    def test_medium_single_mode_untouched(self):
        raw, fake, decoder = _payload(GATE), RustLikeEnds(), Decoder()
        with _patched({EXPORT: fake}):
            result = response_decode.decode(raw, decoder)
        self.assertEqual(result, (len(raw), raw[:3]))
        self.assertEqual((fake.calls, decoder.calls), ([], 1))


if __name__ == "__main__":
    unittest.main()
