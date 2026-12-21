"""Standalone, in-memory experiment: single-span byte delta sent as JSON.

Nothing here touches the real protocol, worker permissions or the filesystem.
Restored bytes are only returned to the caller; they are never applied.
"""

import base64
import hashlib
import itertools
import json
import unittest

FIELDS = {"base_sha256", "start", "end", "replacement", "result_sha256"}


class DeltaError(ValueError):
    """The delta, its base or its result cannot be trusted."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def changed_span(base, target):
    """Return (start, base_end, target_end) without common prefix and suffix."""
    limit = min(len(base), len(target))
    start = 0
    while start < limit and base[start] == target[start]:
        start += 1
    suffix = 0
    # The suffix must not overlap the prefix, which matters for repeated bytes.
    while suffix < limit - start and base[-1 - suffix] == target[-1 - suffix]:
        suffix += 1
    return start, len(base) - suffix, len(target) - suffix


def dump(fields):
    return json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")


def encode_delta(base, target):
    start, base_end, target_end = changed_span(base, target)
    fields = {
        "base_sha256": sha256(base),
        "start": start,
        "end": base_end,
        "replacement": base64.b64encode(target[start:target_end]).decode("ascii"),
        "result_sha256": sha256(target),
    }
    return dump(fields)


def select_payload(base, target):
    """Pick the delta only if its whole JSON is smaller than the raw target."""
    # Raw size is a strict baseline: real full-file JSON adds escaping on top.
    wire = encode_delta(base, target)
    return ("delta", wire) if len(wire) < len(target) else ("full", target)


def unique_object(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise DeltaError("duplicate key")
    return fields


def parse_delta(wire):
    try:
        fields = json.loads(wire.decode("utf-8"), object_pairs_hook=unique_object)
    except (ValueError, RecursionError) as error:
        raise DeltaError("malformed JSON: {}".format(error)) from error
    if not isinstance(fields, dict) or set(fields) != FIELDS:
        raise DeltaError("unexpected fields")
    # bool is a subclass of int, so isinstance would accept true and false.
    if type(fields["start"]) is not int or type(fields["end"]) is not int:
        raise DeltaError("index must be an integer")
    return fields


def decode_replacement(text):
    if not isinstance(text, str):
        raise DeltaError("replacement must be base64 text")
    try:
        data = base64.b64decode(text, validate=True)
    except ValueError as error:
        raise DeltaError("replacement is not base64") from error
    if base64.b64encode(data).decode("ascii") != text:
        raise DeltaError("replacement is not canonical base64")
    return data


def restore(wire, base, trusted_base_sha, trusted_result_sha):
    """Rebuild the target; trusted hashes come from outside the payload."""
    fields = parse_delta(wire)
    if sha256(base) != trusted_base_sha:
        raise DeltaError("base differs from trusted hash")
    if fields["base_sha256"] != trusted_base_sha:
        raise DeltaError("delta names another base")
    if fields["result_sha256"] != trusted_result_sha:
        raise DeltaError("delta names another result")
    start, end = fields["start"], fields["end"]
    if not 0 <= start <= end <= len(base):
        raise DeltaError("range is outside the base")
    result = base[:start] + decode_replacement(fields["replacement"]) + base[end:]
    if sha256(result) != trusted_result_sha:
        raise DeltaError("restored bytes differ from trusted hash")
    return result


class DeltaRoundTripTests(unittest.TestCase):
    def assert_round_trip(self, base, target):
        wire = encode_delta(base, target)
        self.assertEqual(restore(wire, base, sha256(base), sha256(target)), target)
        return json.loads(wire)

    def test_expected_spans(self):
        cases = {
            "both empty": (b"", b"", 0, 0, b""),
            "from empty": (b"", b"new", 0, 0, b"new"),
            "to empty": (b"old", b"", 0, 3, b""),
            "unchanged": (b"same", b"same", 4, 4, b""),
            "insert at start": (b"bc", b"abc", 0, 0, b"a"),
            "insert in middle": (b"ac", b"abc", 1, 1, b"b"),
            "insert at end": (b"ab", b"abc", 2, 2, b"c"),
            "delete in middle": (b"abc", b"ac", 1, 2, b""),
            "replace": (b"a1z", b"a23z", 1, 2, b"23"),
            "separate edits": (b"a1b2c", b"a3b4c", 1, 4, b"3b4"),
            "repeated bytes grow": (b"aaaa", b"aaaaaa", 4, 4, b"aa"),
            "repeated bytes shrink": (b"aaaaaa", b"aaaa", 4, 6, b""),
            # These two characters share their first two UTF-8 bytes.
            "inside character": ("\uac00".encode(), "\uac01".encode(), 2, 3, b"\x81"),
        }
        for name, (base, target, start, end, replacement) in cases.items():
            with self.subTest(name):
                fields = self.assert_round_trip(base, target)
                self.assertEqual((fields["start"], fields["end"]), (start, end))
                self.assertEqual(base64.b64decode(fields["replacement"]), replacement)

    def test_line_endings_and_non_utf8_bytes_are_preserved(self):
        self.assert_round_trip(b"a\r\nb\r\n", b"a\r\nB\r\n")
        self.assert_round_trip(b"a\r\nb\r\n", b"a\nb\n")
        self.assert_round_trip(b"a\nb", b"a\r\nb\r\n")
        self.assert_round_trip(b"\x00\xff\x00", b"\x00\xfe\xff\x00")

    def test_all_short_two_letter_pairs(self):
        words = [
            bytes(letters)
            for size in range(5)
            for letters in itertools.product(b"ab", repeat=size)
        ]
        for base, target in itertools.product(words, repeat=2):
            with self.subTest(base=base, target=target):
                self.assert_round_trip(base, target)


class PayloadSelectionTests(unittest.TestCase):
    def test_small_input_and_full_rewrite_use_full_content(self):
        cases = [(b"", b""), (b"a", b"b"), (b"old\n", b"new\n")]
        cases.append((b"a" * 4000, b"b" * 4000))
        for base, target in cases:
            with self.subTest(size=len(target)):
                self.assertEqual(select_payload(base, target), ("full", target))

    def test_delta_must_be_strictly_smaller(self):
        # Wire size is constant while the index has three digits.
        size = len(encode_delta(b"x" * 100, b"x" * 100 + b"y"))
        self.assertTrue(100 < size < 999)
        for length, expected in ((size - 1, "full"), (size, "delta")):
            with self.subTest(length=length):
                base = b"x" * length
                target = base + b"y"
                self.assertEqual(len(encode_delta(base, target)), size)
                self.assertEqual(select_payload(base, target)[0], expected)

    def test_local_edit_in_long_file_saves_bytes(self):
        lines = ["line {:04d}\r\n".format(index) for index in range(4000)]
        base = "".join(lines).encode("utf-8")
        lines[2000] = "\uc218\uc815 2000\r\n"
        target = "".join(lines).encode("utf-8")
        kind, wire = select_payload(base, target)
        self.assertEqual(kind, "delta")
        self.assertLess(len(wire), len(target) // 50)
        self.assertEqual(restore(wire, base, sha256(base), sha256(target)), target)


class DeltaRejectionTests(unittest.TestCase):
    def setUp(self):
        self.base = b"abcdef"
        self.target = b"abXYef"
        self.wire = encode_delta(self.base, self.target)

    def assert_rejected(self, message, wire=None, base=None, trusted=None):
        wire = self.wire if wire is None else wire
        base = self.base if base is None else base
        trusted = trusted or (sha256(self.base), sha256(self.target))
        with self.assertRaisesRegex(DeltaError, message):
            restore(wire, base, *trusted)

    def altered(self, **changes):
        return dump({**json.loads(self.wire), **changes})

    def test_invalid_ranges(self):
        for start, end in ((-1, 4), (4, 2), (2, 7), (7, 7), (-2, -1)):
            with self.subTest(start=start, end=end):
                self.assert_rejected("range", self.altered(start=start, end=end))

    def test_non_integer_indexes(self):
        values = (True, False, 2.0, "2", None)
        for key, value in itertools.product(("start", "end"), values):
            with self.subTest(key=key, value=value):
                self.assert_rejected("integer", self.altered(**{key: value}))

    def test_wrong_base_and_result(self):
        good_base, good_result, wrong = sha256(self.base), sha256(self.target), "0" * 64
        self.assert_rejected("base differs", base=b"abcdeg")
        self.assert_rejected("base differs", trusted=(wrong, good_result))
        self.assert_rejected("another base", self.altered(base_sha256=wrong))
        self.assert_rejected("another result", trusted=(good_base, wrong))
        self.assert_rejected("another result", self.altered(result_sha256=wrong))
        # A forged delta can be self-consistent and still miss the trusted hash.
        self.assert_rejected("another result", encode_delta(self.base, b"abZZef"))

    def test_tampered_edit(self):
        self.assert_rejected("restored bytes", self.altered(replacement="WFg="))
        self.assert_rejected("restored bytes", self.altered(start=1))
        self.assert_rejected("restored bytes", self.altered(end=5))

    def test_invalid_replacement(self):
        for value in ("WFk", "WF k=", "WFl=", "\uac00", None, 1):
            with self.subTest(value=value):
                self.assert_rejected("base64", self.altered(replacement=value))

    def test_malformed_payload(self):
        for wire in (b"", b"{", b"\xff", self.wire[:-1], self.wire + b"x"):
            with self.subTest(wire=wire):
                self.assert_rejected("malformed", wire)
        self.assert_rejected("duplicate", self.wire[:-1] + b',"start":2}')
        missing = dict.fromkeys(FIELDS - {"end"}, 0)
        for wire in (b"[]", b"null", dump(missing), self.altered(path="x")):
            with self.subTest(wire=wire):
                self.assert_rejected("unexpected fields", wire)


if __name__ == "__main__":
    unittest.main()
