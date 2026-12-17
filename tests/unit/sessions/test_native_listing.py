"""Native session listing adapter: packed calls, fallback and validation."""

import copy
import unittest
from unittest import mock

import native_metrics
import session_listing


_SYMBOL = "ccc_session_listing"


def _alias(index):
    return format(index, "016x")


def _summary(connected, disconnected, current):
    return {"connected": connected, "disconnected": disconnected, "current": current}


class _Listing:
    """Fake native export recording every packed call."""

    def __init__(self, result=0, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        if self.error is not None:
            raise self.error
        return self.result


class _Snapshot(dict):
    pass


class _AliasText(str):
    pass


class _AliasList(list):
    pass


class NativeListingTest(unittest.TestCase):
    def setUp(self):
        self.listing = _Listing()
        self.functions = {_SYMBOL: self.listing}
        patcher = mock.patch.object(
            native_metrics, "_load", side_effect=lambda: self.functions
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _snapshot(self, sessions, disconnected):
        return {"sessions": sessions, "disconnected": disconnected}

    def _assert_invalid(self, snapshot, current):
        with self.assertRaises(ValueError) as caught:
            session_listing.summarize(snapshot, current)
        self.assertEqual(str(caught.exception), "invalid input")

    def test_uses_flat_native_metrics_module(self):
        self.assertIs(session_listing.native_metrics, native_metrics)

    def test_packs_current_then_connected_then_disconnected(self):
        a, b, c, d = (_alias(i) for i in (1, 2, 3, 4))
        self.listing.result = 1
        result = session_listing.summarize(self._snapshot([a, b], [c]), a)
        self.assertEqual(result, _summary(2, 1, "connected"))
        first = ((a + a + b + c).encode("ascii"), 64, 2, 1)
        self.assertEqual(self.listing.calls, [first])
        self.listing.result = 0
        result = session_listing.summarize(self._snapshot([a, b], [c]), d)
        self.assertEqual(result, _summary(2, 1, "unknown"))
        second = ((d + a + b + c).encode("ascii"), 64, 2, 1)
        self.assertEqual(self.listing.calls, [first, second])
        self.assertIs(type(self.listing.calls[1][0]), bytes)

    def test_packed_bytes_are_unchanged_aliases(self):
        current = "0123456789abcdef"
        session_listing.summarize(self._snapshot([], []), current)
        self.assertEqual(self.listing.calls, [(b"0123456789abcdef", 16, 0, 0)])

    def test_native_agreement_returns_membership(self):
        cases = ((1, _alias(1), "connected"), (2, _alias(3), "disconnected"),
                 (0, _alias(9), "unknown"))
        for code, current, membership in cases:
            self.listing.result = code
            snapshot = self._snapshot([_alias(1), _alias(2)], [_alias(3)])
            result = session_listing.summarize(snapshot, current)
            self.assertEqual(result, _summary(2, 1, membership))

    def test_boundary_lists_call_native(self):
        sessions = [_alias(i) for i in range(32)]
        disconnected = [_alias(i) for i in range(32, 64)]
        self.listing.result = 2
        result = session_listing.summarize(
            self._snapshot(sessions, disconnected), _alias(63)
        )
        self.assertEqual(result, _summary(32, 32, "disconnected"))
        payload, byte_len, connected, gone = self.listing.calls[0]
        self.assertEqual((byte_len, connected, gone), (16 * 65, 32, 32))
        self.assertEqual(len(payload), 16 * 65)

    def test_wrong_in_range_result_uses_python(self):
        snapshot = self._snapshot([_alias(1)], [_alias(2)])
        for code in (0, 2):
            self.listing.result = code
            result = session_listing.summarize(snapshot, _alias(1))
            self.assertEqual(result, _summary(1, 1, "connected"))
        self.listing.result = 2
        result = session_listing.summarize(snapshot, _alias(9))
        self.assertEqual(result, _summary(1, 1, "unknown"))

    def test_unexpected_results_and_errors_use_python(self):
        snapshot = self._snapshot([_alias(1)], [_alias(2)])
        for value in (-1, 3, True, "1", None, 1.0):
            self.listing.result = value
            result = session_listing.summarize(snapshot, _alias(2))
            self.assertEqual(result, _summary(1, 1, "disconnected"))
        for error in (OSError("x"), ValueError("x"), TypeError("x")):
            self.listing.error = error
            result = session_listing.summarize(snapshot, _alias(2))
            self.assertEqual(result, _summary(1, 1, "disconnected"))

    def test_missing_library_or_symbol_uses_python(self):
        snapshot = self._snapshot([_alias(1)], [])
        for functions in (None, {}, {"ccc_version": self.listing}, []):
            self.functions = functions
            result = session_listing.summarize(snapshot, _alias(1))
            self.assertEqual(result, _summary(1, 0, "connected"))
        self.assertEqual(self.listing.calls, [])

    def test_load_exception_uses_python(self):
        with mock.patch.object(native_metrics, "_load", side_effect=OSError("x")):
            result = session_listing.summarize(self._snapshot([], []), _alias(1))
        self.assertEqual(result, _summary(0, 0, "unknown"))

    def test_dict_subclass_uses_python_without_native(self):
        snapshot = _Snapshot(sessions=[_alias(1)], disconnected=[_alias(2)])
        result = session_listing.summarize(snapshot, _alias(2))
        self.assertEqual(result, _summary(1, 1, "disconnected"))
        self.assertEqual(self.listing.calls, [])

    def test_str_and_list_subclasses_use_python_without_native(self):
        snapshot = self._snapshot([_AliasText(_alias(1))], [])
        result = session_listing.summarize(snapshot, _alias(1))
        self.assertEqual(result, _summary(1, 0, "connected"))
        snapshot = self._snapshot(_AliasList([_alias(1)]), [])
        result = session_listing.summarize(snapshot, _alias(1))
        self.assertEqual(result, _summary(1, 0, "connected"))
        result = session_listing.summarize(
            self._snapshot([], []), _AliasText(_alias(1))
        )
        self.assertEqual(result, _summary(0, 0, "unknown"))
        self.assertEqual(self.listing.calls, [])

    def test_invalid_current_raises_without_native(self):
        snapshot = self._snapshot([_alias(1)], [])
        upper = "abcdef0123456789".upper()
        for current in (None, "", upper, "ABCDEFABCDEFABCD", _alias(1)[:15],
                        _alias(1) + "0", "g" * 16, 1, b"0" * 16):
            self._assert_invalid(snapshot, current)
        for bad in (None, [], "x", snapshot.items()):
            self._assert_invalid(bad, _alias(1))
        self.assertEqual(self.listing.calls, [])

    def test_malformed_lists_raise_without_native(self):
        upper = "abcdef0123456789".upper()
        cases = (
            {"sessions": [_alias(1)]},
            {"disconnected": []},
            self._snapshot(None, []),
            self._snapshot((), []),
            self._snapshot([], "0" * 16),
            self._snapshot([_alias(i) for i in range(33)], []),
            self._snapshot([], [_alias(i) for i in range(33)]),
            self._snapshot([upper], []),
            self._snapshot([], [1]),
            self._snapshot([b"0" * 16], []),
        )
        for snapshot in cases:
            self._assert_invalid(snapshot, _alias(1))
        self.assertEqual(self.listing.calls, [])

    def test_duplicates_and_overlap_raise_even_if_native_accepts(self):
        cases = (
            self._snapshot([_alias(1), _alias(1)], []),
            self._snapshot([], [_alias(2), _alias(2)]),
            self._snapshot([_alias(1)], [_alias(1)]),
        )
        for code in (-1, 1, 0):
            self.listing.result = code
            for snapshot in cases:
                self._assert_invalid(snapshot, _alias(1))
        self.assertEqual(len(self.listing.calls), 9)

    def test_inputs_are_not_mutated(self):
        self.listing.result = 1
        sessions = [_alias(1), _alias(2)]
        disconnected = [_alias(3)]
        snapshot = self._snapshot(sessions, disconnected)
        before = copy.deepcopy(snapshot)
        session_listing.summarize(snapshot, _alias(1))
        self.assertEqual(snapshot, before)
        self.assertIs(snapshot["sessions"], sessions)
        self.assertIs(snapshot["disconnected"], disconnected)

    def test_result_never_discloses_aliases(self):
        self.listing.result = 1
        snapshot = self._snapshot([_alias(1)], [_alias(2)])
        result = session_listing.summarize(snapshot, _alias(1))
        self.assertEqual(list(result), ["connected", "disconnected", "current"])
        self.assertNotIn(_alias(1), repr(result))
        self.assertNotIn(_alias(2), repr(result))


def _real_listing():
    try:
        functions = native_metrics._load()
    except Exception:
        return None
    if type(functions) is not dict:
        return None
    return functions.get(_SYMBOL)


@unittest.skipUnless(_real_listing() is not None, "native ccc_session_listing unavailable")
class RealLibraryTest(unittest.TestCase):
    def setUp(self):
        self.function = _real_listing()

    def _call(self, current, sessions, disconnected, byte_len=None):
        aliases = [current, *sessions, *disconnected]
        payload = "".join(aliases).encode("ascii")
        size = len(payload) if byte_len is None else byte_len
        return self.function(payload, size, len(sessions), len(disconnected))

    def test_valid_membership(self):
        self.assertEqual(self._call(_alias(1), [_alias(1)], [_alias(2)]), 1)
        self.assertEqual(self._call(_alias(2), [_alias(1)], [_alias(2)]), 2)
        self.assertEqual(self._call(_alias(9), [_alias(1)], [_alias(2)]), 0)
        self.assertEqual(self._call(_alias(9), [], []), 0)

    def test_boundary(self):
        sessions = [_alias(i) for i in range(32)]
        disconnected = [_alias(i) for i in range(32, 64)]
        self.assertEqual(self._call(_alias(40), sessions, disconnected), 2)
        more = sessions + [_alias(99)]
        self.assertEqual(self._call(_alias(40), more, []), -1)

    def test_invalid(self):
        upper = "abcdef0123456789".upper()
        self.assertEqual(self._call(upper, [], []), -1)
        self.assertEqual(self._call(_alias(9), [_alias(1), _alias(1)], []), -1)
        self.assertEqual(self._call(_alias(9), [_alias(1)], [_alias(1)]), -1)
        self.assertEqual(self._call(_alias(9), [_alias(1)], [], byte_len=31), -1)
        self.assertEqual(self._call(_alias(9), [_alias(1)], [], byte_len=16), -1)

    def test_summarize_matches_python(self):
        snapshot = {"sessions": [_alias(1)], "disconnected": [_alias(2)]}
        result = session_listing.summarize(snapshot, _alias(2))
        self.assertEqual(result, _summary(1, 1, "disconnected"))


if __name__ == "__main__":
    unittest.main()
