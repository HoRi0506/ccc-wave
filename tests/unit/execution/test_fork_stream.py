"""Compare streaming replay with the original split-based parser."""

import json
import tracemalloc
import unittest
from unittest.mock import patch

import fork_usage


_FIELDS = ('input_tokens', 'cached_input_tokens', 'output_tokens')
_GOOD = (
    b'{"type":"turn.completed","usage":{"input_tokens":8,'
    b'"cached_input_tokens":2,"output_tokens":5}}'
)
_COUNTS = (8, 2, 5)


def _reject_constant(value):
    raise ValueError('Invalid JSON constant')


def _split_counts(raw):
    if not isinstance(raw, bytes):
        return None
    result = None
    completed = 0
    try:
        for line in raw.split(b'\n'):
            line = line.decode('utf-8')
            if not line.strip():
                continue
            event = json.loads(line, parse_constant=_reject_constant)
            if type(event) is not dict or event.get('type') != 'turn.completed':
                continue
            completed += 1
            if completed != 1:
                return None
            usage = event.get('usage')
            if type(usage) is not dict:
                return None
            result = tuple(usage.get(key) for key in _FIELDS)
            if any(type(value) is not int or value < 0 for value in result):
                return None
            if result[1] > result[0]:
                return None
    except (UnicodeError, ValueError, TypeError, OverflowError, RecursionError):
        return None
    return result if completed == 1 else None


class ForkStreamTests(unittest.TestCase):
    def assert_counts(self, raw, expected):
        self.assertEqual(_split_counts(raw), expected)
        self.assertEqual(fork_usage._python_counts(raw), expected)

    def assert_variants(self, raw, expected):
        for candidate in (raw, b' ' * 32768 + raw):
            with self.subTest(size=len(candidate), prefix=raw[:120]):
                self.assert_counts(candidate, expected)

    def test_exact_size_boundaries(self):
        for size in (32767, 32768, 32769):
            for ending in (b'', b'\n'):
                raw = b'\n' * (size - len(_GOOD) - len(ending)) + _GOOD + ending
                with self.subTest(size=size, ending=ending):
                    self.assertEqual(len(raw), size)
                    with patch.object(fork_usage, '_iter_lines',
                                      wraps=fork_usage._iter_lines) as lines:
                        self.assert_counts(raw, _COUNTS)
                    self.assertEqual(lines.call_count, int(size >= 32768))

    def test_iterator_matches_lf_split_including_empty_final_line(self):
        for raw in (b'', b'\n', b'\n\n', b'a', b'a\n', b'a\n\nb',
                    b'a\r\nb\r', b'a\rb', b'\r', b'\r\n',
                    b'x' * 65536 + b'\n' + _GOOD):
            with self.subTest(prefix=raw[:80]):
                self.assertEqual(list(fork_usage._iter_lines(raw)),
                                 raw.split(b'\n'))

    def test_valid_records_and_line_endings(self):
        for raw in (
                _GOOD,
                b'\n\n' + _GOOD + b'\n\n',
                b' \t\r\n' + _GOOD + b'\r\n \t\r\n',
                b'\r' + _GOOD + b'\r',
                b'{}\r\n' + _GOOD,
                b'null\ntrue\nfalse\n42\n[]\n{}\n' + _GOOD,
                '"한글"\n'.encode('utf-8') + _GOOD,
                b'\xe2\x80\x83\n' + _GOOD,
                b'[' + _GOOD + b']\n' + _GOOD,
                b'{"nested":' + _GOOD + b'}\n' + _GOOD,
                b'{}\n' * 20000 + _GOOD,
                _GOOD + b'\n' + b'{}\n' * 20000,
                b' ' * 65536 + _GOOD):
            self.assert_variants(raw, _COUNTS)

    def test_invalid_records_and_missing_or_duplicate_completions(self):
        for raw in (
                b'', b' \t\r\n', b'{}',
                b'{"type":"turn.completed"}',
                b'{"type":"turn.completed","usage":null}',
                b'{"type":"turn.completed","usage":[]}',
                b'{"type":"turn.completed","usage":{}}',
                b'{"type":"turn.completed","usage":{"input_tokens":8}}',
                _GOOD + b'\n' + _GOOD,
                b'{}\r' + _GOOD, _GOOD + b'\r{}',
                b'\xff\n' + _GOOD, _GOOD + b'\n\xff',
                b'\xc3\n\xa9\n' + _GOOD,
                b'{\n' + _GOOD, _GOOD + b'\n[',
                _GOOD + b' trailing', _GOOD + b'\nNaN',
                b'Infinity\n' + _GOOD, b'-Infinity\n' + _GOOD,
                b'{"extra":NaN}\n' + _GOOD,
                b'\xe2\x80\x83' + _GOOD):
            self.assert_variants(raw, None)

    def test_counter_validation_and_arbitrary_precision(self):
        for counts in ((0, 0, 0), (8, 8, 5),
                       (10 ** 100, 10 ** 90, 10 ** 80)):
            raw = json.dumps(dict(type='turn.completed',
                                  usage=dict(zip(_FIELDS, counts)))).encode()
            self.assert_variants(raw, counts)
        for index in range(3):
            for value in (-1, True, False, None, 1.0, '1', float('nan'),
                          float('inf'), float('-inf')):
                counts = list(_COUNTS)
                counts[index] = value
                raw = json.dumps(dict(type='turn.completed',
                                      usage=dict(zip(_FIELDS, counts)))).encode()
                self.assert_variants(raw, None)
        raw = _GOOD.replace(b'"cached_input_tokens":2',
                            b'"cached_input_tokens":9')
        self.assert_variants(raw, None)

    def test_rejection_stops_requesting_lines(self):
        original = fork_usage._iter_lines
        for prefix in (_GOOD + b'\n' + _GOOD,
                       b'{"type":"turn.completed"}', b'{'):
            seen = []

            def tracked(raw):
                for line in original(raw):
                    seen.append(line)
                    yield line

            raw = prefix + b'\n\xff\n' + b' ' * 32768
            with patch.object(fork_usage, '_iter_lines', side_effect=tracked):
                self.assertIsNone(fork_usage._python_counts(raw))
            self.assertEqual(seen, prefix.split(b'\n'))

    def test_bytes_subclasses_keep_split_and_do_not_call_len(self):
        for size in (32767, 32768, 32769):
            calls = []

            class SplitBytes(bytes):
                def __len__(self):
                    raise AssertionError('subclass length must not be inspected')

                def split(self, separator):
                    calls.append(separator)
                    return super().split(separator)

            raw = SplitBytes(b' ' * (size - len(_GOOD)) + _GOOD)
            with patch.object(fork_usage, '_iter_lines',
                              side_effect=AssertionError('must use split')):
                self.assert_counts(raw, _COUNTS)
            self.assertEqual(calls, [b'\n', b'\n'])

    def test_subclass_split_exception_behavior_is_preserved(self):
        caught = (UnicodeError, ValueError, TypeError, OverflowError,
                  RecursionError)
        for failure in caught + (RuntimeError, StopIteration):
            class SplitBytes(bytes):
                def split(self, separator):
                    raise failure('split failed')

            for raw in (SplitBytes(_GOOD), SplitBytes(b' ' * 32768 + _GOOD)):
                for counts in (_split_counts, fork_usage._python_counts):
                    with self.subTest(failure=failure, parser=counts.__name__):
                        if failure in caught:
                            self.assertIsNone(counts(raw))
                        else:
                            with self.assertRaises(failure):
                                counts(raw)

    def test_non_bytes_are_unchanged(self):
        for raw in (None, '', _GOOD.decode(), bytearray(_GOOD),
                    memoryview(_GOOD), 8, object()):
            self.assert_counts(raw, None)

    def test_tracemalloc_peak_against_split_reference(self):
        if tracemalloc.is_tracing():
            self.skipTest('requires a separate tracemalloc session')
        raw = b'{}\n' * 50000 + _GOOD

        def measure(counts):
            tracemalloc.start()
            try:
                result = counts(raw)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            self.assertEqual(result, _COUNTS)
            return peak

        split_peak = measure(_split_counts)
        streaming_peak = measure(fork_usage._python_counts)
        self.assertLess(streaming_peak, split_peak // 4)


if __name__ == '__main__':
    unittest.main()
