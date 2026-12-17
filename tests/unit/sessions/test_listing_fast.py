import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

import session_listing as listing


def alias(index):
    return f"{index:016x}"


def make_snapshot(connected=(), disconnected=()):
    return {
        "sessions": [alias(index) for index in connected],
        "disconnected": [alias(index) for index in disconnected],
    }


@contextmanager
def native_result(result):
    function = Mock(return_value=result)
    loader = Mock(return_value={"ccc_session_listing": function})
    with patch.object(listing, "native_metrics", SimpleNamespace(_load=loader)):
        yield function, loader


class ListingFastTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = make_snapshot([1], [2])
        self.current = alias(1)
        self.expected = {"connected": 1, "disconnected": 1, "current": "connected"}

    def test_native_success_skips_python_validation(self):
        cases = [
            ([0, 1], [2], 0, 1, "connected"),
            ([0, 1], [2], 2, 2, "disconnected"),
            ([0, 1], [2], 3, 0, "unknown"),
            ([], [], 0, 0, "unknown"),
            ([], [2], 2, 2, "disconnected"),
        ]
        for connected, disconnected, current, code, membership in cases:
            snapshot = make_snapshot(connected, disconnected)
            before = {key: value.copy() for key, value in snapshot.items()}
            with self.subTest(current=current, code=code), native_result(code) as spies:
                function, loader = spies
                with patch.object(listing, "_python_summary") as fallback:
                    fallback.side_effect = AssertionError("unexpected full fallback")
                    result = listing.summarize(snapshot, alias(current))
                self.assertEqual(result, {
                    "connected": len(connected),
                    "disconnected": len(disconnected),
                    "current": membership,
                })
                self.assertEqual(list(result), ["connected", "disconnected", "current"])
                self.assertEqual(snapshot, before)
                payload = (alias(current) + "".join(
                    snapshot["sessions"] + snapshot["disconnected"]
                )).encode("ascii")
                function.assert_called_once_with(
                    payload, len(payload), len(connected), len(disconnected)
                )
                loader.assert_called_once_with()
                fallback.assert_not_called()

    def test_fast_path_checks_each_alias_format_once(self):
        with native_result(1), patch.object(listing, "_ALIAS", wraps=listing._ALIAS) as pattern:
            self.assertEqual(listing.summarize(self.snapshot, self.current), self.expected)
        self.assertEqual(pattern.fullmatch.call_count, 3)

    def test_invalid_native_results_use_full_fallback(self):
        for code in (-1, 3, None, True, 1.0, "1"):
            with self.subTest(code=code), native_result(code) as (function, _):
                with patch.object(listing, "_python_summary", wraps=listing._python_summary) as fallback:
                    self.assertEqual(listing.summarize(self.snapshot, self.current), self.expected)
                    fallback.assert_called_once_with(self.snapshot, self.current)
                function.assert_called_once()

    def test_every_wrong_membership_code_uses_full_fallback(self):
        memberships = [(1, "connected"), (2, "disconnected"), (9, "unknown")]
        for current, expected in memberships:
            for code, candidate in enumerate(("unknown", "connected", "disconnected")):
                if candidate == expected:
                    continue
                with native_result(code):
                    with patch.object(listing, "_python_summary", wraps=listing._python_summary) as fallback:
                        result = listing.summarize(self.snapshot, alias(current))
                        self.assertEqual(result, {"connected": 1, "disconnected": 1, "current": expected})
                        fallback.assert_called_once_with(self.snapshot, alias(current))

    def test_missing_old_or_broken_native_falls_back(self):
        broken = Mock(side_effect=RuntimeError("native failure"))
        modules = [
            None,
            SimpleNamespace(_load=Mock(return_value={})),
            SimpleNamespace(_load=Mock(return_value=[])),
            SimpleNamespace(_load=Mock(side_effect=OSError("load failure"))),
            SimpleNamespace(_load=Mock(return_value={"ccc_session_listing": broken})),
            SimpleNamespace(_load=Mock(return_value={"ccc_session_listing": object()})),
        ]
        for module in modules:
            with patch.object(listing, "native_metrics", module):
                with patch.object(listing, "_python_summary", wraps=listing._python_summary) as fallback:
                    self.assertEqual(listing.summarize(self.snapshot, self.current), self.expected)
                    fallback.assert_called_once_with(self.snapshot, self.current)

    def test_duplicates_rejected_even_with_plausible_native_result(self):
        cases = [
            ([1, 1], [], 9, 0),
            ([], [2, 2], 9, 0),
            ([1, 2], [3, 2], 2, 1),
            ([1, 1], [], 1, 1),
            ([], [2, 2], 2, 2),
        ]
        for connected, disconnected, current, code in cases:
            snapshot = make_snapshot(connected, disconnected)
            with native_result(code) as (function, _):
                with patch.object(listing, "_python_summary", wraps=listing._python_summary) as fallback:
                    with self.assertRaisesRegex(ValueError, "^invalid input$"):
                        listing.summarize(snapshot, alias(current))
                    fallback.assert_called_once_with(snapshot, alias(current))
                function.assert_called_once()

    def test_maximum_lists_use_fast_path(self):
        snapshot = make_snapshot(range(32), range(32, 64))
        for current, code, membership in [(0, 1, "connected"), (63, 2, "disconnected"), (64, 0, "unknown")]:
            with native_result(code) as (function, _):
                with patch.object(listing, "_python_summary", side_effect=AssertionError("fallback")):
                    result = listing.summarize(snapshot, alias(current))
                self.assertEqual(result, {"connected": 32, "disconnected": 32, "current": membership})
                self.assertEqual(function.call_args.args[1:], (1040, 32, 32))

    def test_malformed_aliases_never_call_native(self):
        malformed = (
            "0" * 15, "0" * 17, "A" * 16, "0" * 15 + "g",
            "0" * 15 + "\n", "0" * 15 + "é", b"0" * 16, None,
        )
        for bad in malformed:
            for field in ("current", "sessions", "disconnected"):
                snapshot = make_snapshot([1], [2])
                current = self.current
                if field == "current":
                    current = bad
                else:
                    snapshot[field] = [bad]
                with native_result(1) as (function, loader):
                    with self.assertRaisesRegex(ValueError, "^invalid input$"):
                        listing.summarize(snapshot, current)
                    function.assert_not_called()
                    loader.assert_not_called()

    def test_invalid_counts_and_containers_never_call_native(self):
        cases = [
            make_snapshot(range(33)),
            make_snapshot([], range(33)),
            {"sessions": (), "disconnected": []},
            {"sessions": [], "disconnected": ()},
            {},
            [],
        ]
        for snapshot in cases:
            with native_result(1) as (function, loader):
                with self.assertRaisesRegex(ValueError, "^invalid input$"):
                    listing.summarize(snapshot, self.current)
                function.assert_not_called()
                loader.assert_not_called()

    def test_subclasses_keep_python_membership_semantics(self):
        class Snapshot(dict):
            pass

        class Aliases(list):
            def __contains__(self, value):
                return True

        class Alias(str):
            pass

        custom_list = {"sessions": Aliases([alias(1)]), "disconnected": []}
        custom_alias = {"sessions": [Alias(alias(1))], "disconnected": [alias(2)]}
        cases = [
            (Snapshot(self.snapshot), self.current, self.expected),
            (custom_list, alias(9), {"connected": 1, "disconnected": 0, "current": "connected"}),
            (self.snapshot, Alias(self.current), self.expected),
            (custom_alias, self.current, self.expected),
            ({"sessions": [alias(1)], "disconnected": Aliases([alias(2)])}, self.current, self.expected),
        ]
        for snapshot, current, expected in cases:
            with native_result(1) as (function, loader):
                with patch.object(listing, "_python_summary", wraps=listing._python_summary) as fallback:
                    self.assertEqual(listing.summarize(snapshot, current), expected)
                    fallback.assert_called_once_with(snapshot, current)
                function.assert_not_called()
                loader.assert_not_called()

    def test_original_subclass_exceptions_are_preserved(self):
        class HashlessAlias(str):
            __hash__ = None

        class BrokenSnapshot(dict):
            def get(self, key):
                raise LookupError("custom get")

        class BrokenAliases(list):
            def __len__(self):
                raise RuntimeError("custom len")

        cases = [
            ({"sessions": [HashlessAlias(alias(1))], "disconnected": []}, TypeError),
            (BrokenSnapshot(), LookupError),
            ({"sessions": BrokenAliases(), "disconnected": []}, RuntimeError),
        ]
        for snapshot, exception in cases:
            with native_result(1) as (function, loader):
                with self.assertRaises(exception):
                    listing.summarize(snapshot, self.current)
                function.assert_not_called()
                loader.assert_not_called()

    def test_native_lookup_is_not_cached(self):
        with native_result(1) as (function, loader):
            self.assertEqual(listing.summarize(self.snapshot, self.current), self.expected)
            self.assertEqual(listing.summarize(self.snapshot, self.current), self.expected)
            self.assertEqual(function.call_count, 2)
            self.assertEqual(loader.call_count, 2)


if __name__ == "__main__":
    unittest.main()
