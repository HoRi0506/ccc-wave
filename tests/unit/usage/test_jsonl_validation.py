"""Independent checks of native line boundaries against exact input bytes."""

import itertools
import unittest

import jsonl_lines


class _IntSubclass(int):
    pass


class JsonlValidationTests(unittest.TestCase):
    def test_valid_boundaries(self):
        cases = (
            (b"", (0,)),
            (b"x", (1,)),
            (b"abc", (3,)),
            (b"\n", (0,)),
            (b"\n\n", (0, 1)),
            (b"\n\n\n", (0, 1, 2)),
            (b"\nx\n\ny", (0, 2, 3, 5)),
            (b"\nx\n\n", (0, 2, 3)),
            (b"ab\ncd\n", (2, 5)),
            (b"ab\ncd", (2, 5)),
            (b"\x00\xff\x0b\x0c\x85\nx\x00", (5, 8)),
            (b"\r\nx\r", (1, 4)),
        )
        for raw, offsets in cases:
            with self.subTest(raw=raw, offsets=offsets):
                self.assertTrue(jsonl_lines._valid(raw, offsets))
                self.assertTrue(jsonl_lines._valid(raw, iter(offsets)))

    def test_missing_added_duplicate_reversed_and_out_of_range_offsets(self):
        raw = b"ab\ncd\nef"
        cases = (
            (),
            (5, 8),
            (2, 8),
            (2, 5),
            (1, 2, 5, 8),
            (2, 4, 5, 8),
            (2, 5, 7, 8),
            (2, 2, 5, 8),
            (2, 5, 5, 8),
            (2, 5, 8, 8),
            (5, 2, 8),
            (8, 5, 2),
            (-1, 2, 5, 8),
            (2, 5, 9),
            (2, 5, 7),
        )
        self.assertTrue(jsonl_lines._valid(raw, (2, 5, 8)))
        for offsets in cases:
            with self.subTest(offsets=offsets):
                self.assertFalse(jsonl_lines._valid(raw, offsets))

    def test_terminal_lf_does_not_allow_a_synthetic_size_boundary(self):
        cases = (
            (b"\n", (0, 1)),
            (b"\n\n", (0, 1, 2)),
            (b"x\n", (1, 2)),
            (b"ab\ncd\n", (2, 5, 6)),
            (b"ab\ncd\n", (2,)),
            (b"ab\ncd\n", (2, 6)),
            (b"\n\n", (1,)),
            (b"\n\nx", (0, 3)),
            (b"\n\nx", (0, 1)),
        )
        for raw, offsets in cases:
            with self.subTest(raw=raw, offsets=offsets):
                self.assertFalse(jsonl_lines._valid(raw, offsets))

    def test_offsets_require_exact_ints(self):
        invalid = (
            True, False, 1.0, 0.0, "1", b"1", None,
            _IntSubclass(1), _IntSubclass(0), complex(1, 0), object(),
        )
        for end in invalid:
            for raw in (b"x", b"\n", b""):
                with self.subTest(raw=raw, end=end):
                    self.assertFalse(jsonl_lines._valid(raw, (end,)))
            with self.subTest(end=end, position="after valid boundary"):
                self.assertFalse(jsonl_lines._valid(b"\nx", (0, end)))

    def test_empty_input_retains_existing_convention(self):
        self.assertFalse(jsonl_lines._valid(b"", []))
        self.assertTrue(jsonl_lines._valid(b"", [0]))
        self.assertFalse(jsonl_lines._valid(b"", [0, 0]))
        self.assertFalse(jsonl_lines._valid(b"", [-1]))
        self.assertFalse(jsonl_lines._valid(b"", [1]))

    def test_production_size_boundaries(self):
        for size in (jsonl_lines.MIN_SIZE, jsonl_lines.MAX_SIZE):
            for final in (b"x", b"\n"):
                raw = b"x" * (size - 1) + final
                expected = size if final == b"x" else size - 1
                with self.subTest(size=size, final=final):
                    self.assertTrue(jsonl_lines._valid(raw, (expected,)))
                    self.assertFalse(jsonl_lines._valid(raw, ()))
                    self.assertFalse(jsonl_lines._valid(raw, (expected - 1,)))
                    self.assertFalse(jsonl_lines._valid(raw, (expected, size)))

    def test_exhaustive_short_inputs_match_independent_byte_enumeration(self):
        for size in range(4):
            for symbols in itertools.product((b"x", b"\n"), repeat=size):
                raw = b"".join(symbols)
                expected = tuple(i for i, byte in enumerate(raw) if byte == 10)
                if not raw.endswith(b"\n"):
                    expected += (size,)
                for count in range(size + 2):
                    for offsets in itertools.product(range(-1, size + 2), repeat=count):
                        self.assertEqual(
                            jsonl_lines._valid(raw, offsets),
                            offsets == expected,
                            (raw, offsets, expected),
                        )


if __name__ == "__main__":
    unittest.main()
