"""Standalone CCC acceptance probe."""
import unittest


def _nonempty_str(value):
    return isinstance(value, str) and value != ""


def matches(entries, expected):
    """Return True iff entries map each request to exactly the expected session."""
    if not isinstance(entries, list) or not isinstance(expected, dict):
        return False
    if not expected:
        return False
    for request, session in expected.items():
        if not _nonempty_str(request) or not _nonempty_str(session):
            return False
    seen = {}
    for entry in entries:
        if not isinstance(entry, list) or len(entry) != 2:
            return False
        session, request = entry
        if not _nonempty_str(session) or not _nonempty_str(request):
            return False
        if request in seen:
            return False
        seen[request] = session
    return seen == expected


class MatchesTest(unittest.TestCase):
    def test_valid_single(self):
        self.assertTrue(matches([["s1", "r1"]], {"r1": "s1"}))

    def test_valid_any_order_and_shared_session(self):
        entries = [["s2", "r3"], ["s1", "r1"], ["s1", "r2"]]
        self.assertTrue(matches(entries, {"r1": "s1", "r2": "s1", "r3": "s2"}))

    def test_duplicate_request_rejected(self):
        self.assertFalse(matches([["s1", "r1"], ["s1", "r1"]], {"r1": "s1"}))
        self.assertFalse(matches([["s1", "r1"], ["s2", "r1"]], {"r1": "s1"}))

    def test_missing_extra_mismatch(self):
        exp = {"r1": "s1", "r2": "s2"}
        self.assertFalse(matches([["s1", "r1"]], exp))
        self.assertFalse(matches([["s1", "r1"], ["s2", "r2"], ["s3", "r3"]], exp))
        self.assertFalse(matches([["s1", "r1"], ["s1", "r2"]], exp))
        self.assertFalse(matches([], exp))

    def test_malformed_entries(self):
        exp = {"r1": "s1"}
        for bad in ([["s1"]], [["s1", "r1", "x"]], [("s1", "r1")], [["", "r1"]],
                    [["s1", ""]], [["s1", 1]], [[None, "r1"]], ["s1r1"], [None],
                    None, "s1", {"r1": "s1"}):
            self.assertFalse(matches(bad, exp), bad)

    def test_malformed_expected(self):
        entries = [["s1", "r1"]]
        for bad in ({}, None, [["r1", "s1"]], {"r1": ""}, {"": "s1"},
                    {"r1": 1}, {"r1": None}):
            self.assertFalse(matches(entries, bad), bad)
        self.assertFalse(matches([], {}))


if __name__ == "__main__":
    unittest.main()
