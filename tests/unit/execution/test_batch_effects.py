"""Optional batch effects preserve scalar settlement and cancellation semantics."""
from concurrent.futures import CancelledError, Future
from itertools import combinations, product
from threading import Event
from unittest import TestCase
from unittest.mock import Mock

from settle_batch import settle_batch


def _word(done, failed, prior):
    order = success = first = count = effects = 0
    adopted = bool(prior)
    for lane in range(1, 9):
        bit = 1 << (lane - 1)
        if not done & bit:
            continue
        if not failed & bit:
            order |= lane << (4 * count)
            success |= bit
            count += 1
            effect = 1
        elif not adopted:
            first = lane
            adopted = True
            effect = 2
        else:
            effect = 3
        effects |= effect << (24 + 2 * (lane - 1))
    actions = 0xA00000 if failed or prior else 0x400000
    return order | (success << 8) | (first << 16) | actions | effects


def _batch(lanes, failed):
    running, errors = {}, {}
    for lane in reversed(lanes):
        future = Future()
        if failed & (1 << (lane - 1)):
            errors[lane] = ValueError(str(lane))
            future.set_exception(errors[lane])
        else:
            future.set_result(lane * 10)
        running[future] = lane
    return set(running), running, {}, errors


def _collect(done, running, results, error):
    for future in sorted(done, key=lambda item: running[item]):
        lane = running.pop(future)
        exc = future.exception()
        if exc is None:
            results[lane] = future.result()
        elif error is None:
            error = exc
    return error


def _unexpected(*args, **kwargs):
    raise AssertionError((args, kwargs))


def _native(calls):
    def call(name, *args):
        calls.append((name, *args))
        word = _word(*args)
        if name == "ccc_settle_effects":
            return word
        if name == "ccc_settle":
            return word & 0xFFFFFF
        raise AssertionError(name)
    return call


class BatchEffectsTests(TestCase):
    def test_all_plain_batches_including_mixed_prior_and_drain(self):
        lanesets = list(combinations(range(1, 9), 1))
        lanesets += list(combinations(range(1, 9), 2))
        for lanes in lanesets:
            for failures, prior, after in product(
                    product((False, True), repeat=len(lanes)), (False, True),
                    (False, True)):
                failed = sum(1 << (lane - 1) for lane, bad in zip(lanes, failures) if bad)
                with self.subTest(lanes=lanes, failed=failed, prior=prior, after=after):
                    done, running, results, errors = _batch(lanes, failed)
                    error = ValueError("prior") if prior else None
                    expected = error if prior else errors[min(errors)] if errors else None
                    cancel = Mock()
                    if not after or expected is not None:
                        cancel.is_set.side_effect = AssertionError("cancel probe")
                    else:
                        cancel.is_set.return_value = False
                    calls = []
                    actual, action = settle_batch(
                        done, running, results, error, cancel, _unexpected,
                        _native(calls), _unexpected, after=after, effects=True)
                    self.assertIs(actual, expected)
                    self.assertEqual(action, 2 if after and expected is not None else 0)
                    self.assertEqual(running, {})
                    self.assertEqual(results, {lane: lane * 10 for lane in lanes
                                               if lane not in errors})
                    name = "ccc_settle_effects" if failed or prior else "ccc_settle"
                    mask = sum(1 << (lane - 1) for lane in lanes)
                    self.assertEqual(calls, [(name, mask, failed, int(prior))])

    def test_default_calls_only_existing_settle(self):
        done, running, results, errors = _batch((1, 3), 1)
        calls = []
        cancel = Mock()
        cancel.is_set.side_effect = AssertionError("cancel probe")
        actual = settle_batch(done, running, results, None, cancel, _unexpected,
                              _native(calls), _unexpected)
        self.assertEqual(actual, (errors[1], 2))
        self.assertEqual(calls, [("ccc_settle", 5, 1, 0)])

    def test_malformed_or_unavailable_effects_fall_back_before_mutation(self):
        class Word(int):
            pass
        valid = _word(5, 1, 0)
        bad_words = [None, True, False, -1, 1 << 63, 1 << 64, float(valid),
                     str(valid), Word(valid), RuntimeError("unavailable")]
        bad_words += [valid ^ (1 << bit) for bit in range(41)]
        for bad in bad_words:
            with self.subTest(bad=bad):
                done, running, results, errors = _batch((1, 3), 1)
                results[4] = "accepted"
                original = dict(running)
                calls = []

                def native(name, *args):
                    self.assertEqual(running, original)
                    self.assertEqual(results, {4: "accepted"})
                    calls.append((name, *args))
                    if name == "ccc_settle_effects":
                        if isinstance(bad, Exception):
                            raise bad
                        return bad
                    self.assertEqual(name, "ccc_settle")
                    return valid & 0xFFFFFF

                cancel = Mock()
                cancel.is_set.side_effect = AssertionError("cancel probe")
                actual = settle_batch(done, running, results, None, cancel,
                                      _unexpected, native, _unexpected, effects=True)
                self.assertEqual(actual, (errors[1], 2))
                self.assertEqual(results, {4: "accepted", 3: 30})
                self.assertEqual(running, {})
                self.assertEqual(calls, [("ccc_settle_effects", 5, 1, 0),
                                         ("ccc_settle", 5, 1, 0)])

    def test_collect_fallback_with_and_without_native_including_drain(self):
        for available, after in product((False, True), repeat=2):
            with self.subTest(available=available, after=after):
                done, running, results, errors = _batch((1, 3), 5)
                native = Mock(return_value=None) if available else None
                collect = Mock(side_effect=_collect)
                action = Mock(side_effect=lambda name, expected, *flags: expected)
                cancel = Mock()
                cancel.is_set.side_effect = AssertionError("cancel probe")
                actual = settle_batch(done, running, results, None, cancel, collect,
                                      native, action, after=after, effects=True)
                self.assertEqual(actual, (errors[1], 2 if after else 0))
                collect.assert_called_once()
                self.assertEqual(running, {})
                self.assertEqual(results, {})
                if after:
                    action.assert_called_once_with("ccc_after", 2, 1, 0)
                else:
                    action.assert_not_called()
                if available:
                    self.assertEqual([call.args[0] for call in native.call_args_list],
                                     ["ccc_settle_effects", "ccc_settle"])

    def test_cancellation_precedence(self):
        for failed, prior in ((0, None), (1, None), (0, ValueError("prior"))):
            done, running, results, errors = _batch((1,), failed)
            cancel = Mock()
            cancel.is_set.return_value = True
            has_error = bool(failed) or prior is not None
            if has_error:
                cancel.is_set.side_effect = AssertionError("cancel probe")
            calls = []
            actual = settle_batch(done, running, results, prior, cancel, _unexpected,
                                  _native(calls), _unexpected, effects=True)
            expected = prior if prior is not None else errors.get(1)
            self.assertIs(actual[0], expected)
            self.assertEqual(actual[1], 2 if has_error else 1)
            self.assertEqual(cancel.is_set.call_count, 0 if has_error else 1)

    def test_unusual_future_preserves_collect_exception(self):
        done, running, results, _ = _batch((1,), 0)
        future = next(iter(done))
        error = ValueError("original collect failure")
        future.exception = Mock(side_effect=error)
        native, action, cancel = Mock(), Mock(), Mock()
        with self.assertRaises(ValueError) as caught:
            settle_batch(done, running, results, None, cancel, _collect,
                         native, action, effects=True)
        self.assertIs(caught.exception, error)
        future.exception.assert_called_once_with()
        native.assert_not_called()
        action.assert_not_called()
        cancel.is_set.assert_not_called()

    def test_cancelled_future_retains_collect_exception(self):
        future = Future()
        future.cancel()
        running, results = {future: 1}, {}
        native, action, cancel = Mock(), Mock(), Mock()
        with self.assertRaises(CancelledError):
            settle_batch({future}, running, results, None, cancel, _collect,
                         native, action, effects=True)
        native.assert_not_called()
        action.assert_not_called()
        cancel.is_set.assert_not_called()
        self.assertEqual(running, {})
        self.assertEqual(results, {})
