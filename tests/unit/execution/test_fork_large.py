import gc
import json
import unittest
import weakref
from unittest import mock

import fork_usage


class ForkLargeTests(unittest.TestCase):
    counts = (11, 3, 7)

    def _completed(self, padding='', usage=None):
        if usage is None:
            usage = dict(zip(fork_usage._FIELDS, self.counts))
        event = dict(type='turn.completed', usage=usage, padding=padding)
        return json.dumps(event, ensure_ascii=False,
                          separators=(',', ':')).encode('utf-8')

    def _sized_line(self, size):
        base = self._completed()
        return self._completed(padding='x' * (size - len(base)))

    def test_line_boundaries_and_view_ownership(self):
        lines = [self._sized_line(size) for size in (32767, 32768, 32769)]
        raw = b'\n'.join(lines) + b'\n'
        actual = list(fork_usage._iter_lines(raw))
        self.assertEqual(actual, raw.split(b'\n'))
        self.assertIs(type(actual[0]), bytes)
        self.assertIs(type(actual[-1]), bytes)
        self.assertEqual(actual[-1], b'')
        for line in actual[1:3]:
            self.assertIs(type(line), memoryview)
            self.assertIs(line.obj, raw)
            self.assertTrue(line.readonly)

    def test_total_length_selects_iterator_with_one_argument(self):
        for size in (32767, 32768, 32769):
            with self.subTest(size=size):
                raw = self._sized_line(size)
                self.assertEqual(len(raw), size)
                with mock.patch.object(
                        fork_usage, '_iter_lines',
                        wraps=fork_usage._iter_lines) as iterator:
                    self.assertEqual(fork_usage._python_counts(raw), self.counts)
                if size >= 32768:
                    iterator.assert_called_once_with(raw)
                else:
                    iterator.assert_not_called()

    def test_small_lines_stay_bytes_in_large_input(self):
        raw = b'{}\n' * 22000
        lines = list(fork_usage._iter_lines(raw))
        self.assertEqual(lines, raw.split(b'\n'))
        self.assertTrue(all(type(line) is bytes for line in lines))

    def test_large_unterminated_line(self):
        for size in (65536, 262144):
            with self.subTest(size=size):
                raw = self._sized_line(size)
                lines = list(fork_usage._iter_lines(raw))
                self.assertEqual(lines, raw.split(b'\n'))
                self.assertEqual(len(lines), 1)
                self.assertIs(type(lines[0]), memoryview)
                self.assertIs(lines[0].obj, raw)
                self.assertEqual(fork_usage._python_counts(raw), self.counts)

    def test_korean_and_emoji(self):
        raw = self._completed(padding='한글🙂' * 8192)
        self.assertGreater(len(raw), 32768)
        self.assertEqual(fork_usage._python_counts(raw), self.counts)
        self.assertEqual(fork_usage._python_counts(raw + b'\n'), self.counts)

    def test_utf8_errors(self):
        valid = self._sized_line(32768)
        invalid = (b'\xff', b'\xf0\x9f\x99',
                   self._completed(padding='x' * 32768 + '🙂')
                   .replace('🙂'.encode('utf-8'), b'\xff'))
        for line in invalid:
            for raw in (line, valid + b'\n' + line, line + b'\n' + valid):
                with self.subTest(length=len(raw)):
                    self.assertIsNone(fork_usage._python_counts(raw))

    def test_crlf_empty_and_whitespace_lines(self):
        raw = (b'\n\r\n \t\r\n'
               + ('\u2003' * 16384).encode('utf-8') + b'\n'
               + self._sized_line(32767) + b'\r\n\n'
               + b' ' * 32768 + b'\n')
        self.assertEqual(fork_usage._python_counts(raw), self.counts)
        for raw in (b'', b'\n', b' ' * 65536, b'\r\n' * 32768):
            with self.subTest(length=len(raw)):
                self.assertIsNone(fork_usage._python_counts(raw))

    def test_bytes_subclass_split_decode_and_strip(self):
        calls = []
        payload = self._completed().decode('utf-8')

        class Text(str):
            def __bool__(self):
                raise AssertionError('subclass text truth test changed')

            def isspace(self):
                raise AssertionError('subclass text must use strip')

            def strip(self):
                calls.append('strip')
                return super().strip()

        class Line:
            def decode(self, encoding):
                calls.append(('decode', encoding))
                return Text(payload)

        class Raw(bytes):
            def split(self, separator):
                calls.append(('split', separator))
                return [Line()]

        with mock.patch.object(fork_usage, '_iter_lines',
                               side_effect=AssertionError('unexpected iterator')):
            self.assertEqual(fork_usage._python_counts(Raw(b'x' * 65536)),
                             self.counts)
        self.assertEqual(calls, [('split', b'\n'), ('decode', 'utf-8'), 'strip'])

    def test_bytes_subclass_split_exceptions(self):
        class Raw(bytes):
            def split(self, separator):
                raise problem

        for error in (UnicodeError, ValueError, TypeError, OverflowError,
                      RecursionError):
            with self.subTest(error=error):
                problem = error('split failed')
                self.assertIsNone(fork_usage._python_counts(Raw(b'x' * 65536)))
        problem = RuntimeError('split failed')
        with self.assertRaises(RuntimeError):
            fork_usage._python_counts(Raw(b'x' * 65536))

    def test_short_circuit_does_not_request_later_lines(self):
        good = self._sized_line(32768)
        bad = self._completed(padding='x' * 32768, usage={})
        original = fork_usage._iter_lines
        for prefix, expected in ((good + b'\n' + good, 2), (bad, 1)):
            with self.subTest(expected=expected):
                seen = []

                def tracked(raw):
                    for line in original(raw):
                        seen.append(len(line))
                        yield line

                with mock.patch.object(fork_usage, '_iter_lines', tracked):
                    self.assertIsNone(fork_usage._python_counts(
                        prefix + b'\n' + b'\xff' * 32768))
                self.assertEqual(len(seen), expected)

    def test_large_event_and_usage_released_before_next_decode(self):
        references = []
        parsed = []

        class Payload:
            pass

        def payload():
            value = Payload()
            references.append(weakref.ref(value))
            return value

        def decode(line, encoding):
            gc.collect()
            self.assertTrue(all(reference() is None for reference in references))
            return str(line, encoding)

        def parse(line, **kwargs):
            parsed.append(True)
            if len(parsed) == 1:
                usage = dict(zip(fork_usage._FIELDS, self.counts))
                usage['extra'] = payload()
                return dict(type='turn.completed', usage=usage, extra=payload())
            return dict(type='ignored', extra=payload())

        raw = b'\n'.join([self._sized_line(32768)] * 3)
        with mock.patch.object(fork_usage, 'str', decode, create=True), \
                mock.patch.object(fork_usage.json, 'loads', parse):
            self.assertEqual(fork_usage._python_counts(raw), self.counts)
        self.assertEqual(len(parsed), 3)
        self.assertEqual(len(references), 4)

    def test_large_numeric_validation_and_malformed_json(self):
        for value in (True, -1, 1.5, None):
            with self.subTest(value=value):
                usage = dict(zip(fork_usage._FIELDS, self.counts))
                usage['input_tokens'] = value
                self.assertIsNone(fork_usage._python_counts(
                    self._completed(padding='x' * 32768, usage=usage)))
        usage = dict(input_tokens=2, cached_input_tokens=3, output_tokens=7)
        self.assertIsNone(fork_usage._python_counts(
            self._completed(padding='x' * 32768, usage=usage)))
        usage = dict(input_tokens=2 ** 100, cached_input_tokens=0,
                     output_tokens=2 ** 100)
        self.assertEqual(fork_usage._python_counts(
            self._completed(padding='x' * 32768, usage=usage)),
            (2 ** 100, 0, 2 ** 100))
        for raw in (b'{"padding":"' + b'x' * 65536,
                    self._sized_line(32768) + b'\n{"value":NaN}'):
            self.assertIsNone(fork_usage._python_counts(raw))

    def test_native_fallback_uses_large_python_path(self):
        raw = self._sized_line(65536)
        with mock.patch.object(fork_usage, '_native_counts', return_value=None):
            self.assertEqual(fork_usage._counts(raw), self.counts)


if __name__ == '__main__':
    unittest.main()
