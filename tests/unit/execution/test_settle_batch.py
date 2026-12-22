"""Behavioral comparisons for fused completion and the original fallback."""
import itertools
import unittest
from concurrent.futures import CancelledError, Future, wait as futures_wait
from threading import Barrier, Event
from unittest.mock import Mock, patch

import ready_queue as ready
from settle_batch import _guard_word, _matches_batch, settle_batch

_DEFAULT = object()


def reference_effects(done, failed, prior):
    """Former production bit-spreading certificate, kept only for parity."""
    success = done ^ failed
    low = (success & -success).bit_length()
    high = success.bit_length()
    order = low | ((high << 4) if high != low else 0)
    first = (failed & -failed).bit_length() if prior == 0 else 0
    actions = 0xA00000 if failed or prior else 0x400000
    planes = done | (failed << 16)
    for shift, mask in ((4, 0x0F0F0F0F), (2, 0x33333333), (1, 0x55555555)):
        planes = (planes | (planes << shift)) & mask
    effects = (planes & 0xFFFF) | ((planes >> 16) << 1)
    if first:
        effects &= ~(1 << (2 * (first - 1)))
    return order | (success << 8) | (first << 16) | actions | (effects << 24)


def packed_settle(done, failed, prior):
    return reference_effects(done, failed, prior) & 0xFFFFFF


def completed(value=None, error=None):
    future = Future()
    if error is None:
        future.set_result(value)
    else:
        future.set_exception(error)
    return future


class SettleBatchTests(unittest.TestCase):
    def test_validator_matches_reference_and_rejects_every_bit_flip(self):
        inputs = [(done, failed, prior) for done in range(1, 256) for failed in range(256)
                  for prior in (0, 1) if bin(done).count("1") <= 2 and not failed & ~done]
        self.assertEqual(len(inputs), 256)
        for done, failed, prior in inputs:
            guard = _guard_word(done, failed, prior)
            word = reference_effects(done, failed, prior)
            for packed, effects in ((word, True), (word & 0xFFFFFF, False)):
                self.assertTrue(_matches_batch(packed, guard, effects))
                self.assertFalse(any(_matches_batch(packed ^ (1 << bit), guard, effects)
                                     for bit in range(64)))

    def execute(self, lanes, failures, prior, cancelled, after, enabled=True, bad=_DEFAULT):
        errors = self.errors
        running = {completed(lane * 10, errors[lane] if lane in failures else None): lane
                   for lane in reversed(lanes)}
        done = set(running)
        seed = next(lane for lane in range(1, 9) if lane not in lanes)
        results = {seed: "accepted"}
        calls = []
        cancel = Mock()

        def poll():
            self.assertFalse(running)
            self.assertEqual(list(results), [seed] + [n for n in lanes if n not in failures])
            return cancelled

        cancel.is_set.side_effect = poll

        def native(name, *args):
            calls.append((name, args))
            if name != "ccc_settle":
                return None
            self.assertEqual(len(running), len(lanes))
            self.assertEqual(results, {seed: "accepted"})
            cancel.is_set.assert_not_called()
            if isinstance(bad, Exception):
                raise bad
            return packed_settle(*args) if bad is _DEFAULT else bad

        collect = Mock(wraps=ready._collect)
        action = Mock(wraps=ready._native_action)
        with patch.object(ready, "_native_call", native if enabled else None):
            error, result_action = settle_batch(
                done, running, results, prior, cancel, collect,
                native if enabled else None, action, after=after)
        state = (list(results.items()), list(running.values()), error, result_action,
                 cancel.is_set.call_count)
        return state, calls, collect, action

    def setUp(self):
        self.errors = {lane: RuntimeError(str(lane)) for lane in range(1, 9)}

    def test_every_single_and_pair_failure_prior_cancellation_and_drain(self):
        groups = itertools.chain(itertools.combinations(range(1, 9), 1),
                                 itertools.combinations(range(1, 9), 2))
        for lanes in groups:
            for bits, prior, cancelled, after in itertools.product(
                    range(1 << len(lanes)), (None, RuntimeError("prior")),
                    (False, True), (False, True)):
                failures = {lane for index, lane in enumerate(lanes) if bits & (1 << index)}
                with self.subTest(lanes=lanes, bits=bits, prior=prior,
                                  cancelled=cancelled, after=after):
                    baseline = self.execute(lanes, failures, prior, cancelled, after, False)
                    actual = self.execute(lanes, failures, prior, cancelled, after)
                    self.assertEqual(actual[0], baseline[0])
                    self.assertEqual([name for name, _ in actual[1]], ["ccc_settle"])
                    actual[2].assert_not_called()
                    actual[3].assert_not_called()
                    self.assertEqual(actual[0][4], int(after and prior is None and not failures))

    def test_invalid_native_fields_and_exceptions_fall_back_without_mutation(self):
        valid = packed_settle(5, 1, 0)
        invalid = [None, True, False, -1, 0, "bad", 1.5, RuntimeError("native")]
        invalid += [valid ^ (1 << bit) for bit in (0, 8, 16, 20, 22)]
        invalid += [valid | (1 << 24), 1 << 100]
        for bad, after in itertools.product(invalid, (False, True)):
            with self.subTest(bad=bad, after=after):
                baseline = self.execute((1, 3), {1}, None, True, after, False)
                actual = self.execute((1, 3), {1}, None, True, after, bad=bad)
                self.assertEqual(actual[0], baseline[0])
                actual[2].assert_called_once()
                self.assertEqual(actual[3].call_count, int(after))
                self.assertEqual(sum(name == "ccc_after" for name, _ in actual[1]), int(after))

    def test_unsupported_shapes_use_original_collect_without_native_probe(self):
        class OtherDict(dict):
            pass

        class OtherSet(set):
            pass

        class OtherFuture(Future):
            pass

        cases = ("empty", "list", "set subclass", "three", "running subclass",
                 "results subclass", "bool", "zero", "nine", "duplicate", "overlap",
                 "result key", "missing", "pending", "cancelled", "subclass", "mock",
                 "override", "condition", "exception")
        for case in cases:
            first, second = completed(1), completed(2)
            done, running, results = {first}, {first: 1, second: 2}, {}
            if case == "empty": done = set()
            elif case == "list": done = [first]
            elif case == "set subclass": done = OtherSet(done)
            elif case == "three":
                third = completed(3)
                done, running = {first, second, third}, {first: 1, second: 2, third: 3}
            elif case == "running subclass": running = OtherDict(running)
            elif case == "results subclass": results = OtherDict()
            elif case in ("bool", "zero", "nine"):
                running[first] = {"bool": True, "zero": 0, "nine": 9}[case]
            elif case == "duplicate": running[second] = 1
            elif case == "overlap": results[1] = "old"
            elif case == "result key": results[9] = "old"
            elif case == "missing": running.pop(first)
            elif case in ("pending", "cancelled", "subclass", "mock"):
                replacement = (OtherFuture() if case == "subclass" else
                               Mock(spec=Future) if case == "mock" else Future())
                if case == "cancelled": replacement.cancel()
                if case == "subclass": replacement.set_result(1)
                done, running = {replacement}, {replacement: 1}
            elif case == "override": first.result = Mock(return_value=1)
            elif case == "condition": first._condition = Mock()
            elif case == "exception": first._exception = "invalid"
            collect, native, action, cancel = Mock(return_value=None), Mock(), Mock(), Mock()
            with self.subTest(case=case):
                self.assertEqual(settle_batch(done, running, results, None, cancel,
                                             collect, native, action, after=False), (None, 0))
                collect.assert_called_once_with(done, running, results, None)
                native.assert_not_called()
                action.assert_not_called()
                cancel.is_set.assert_not_called()

    def test_cancelled_future_preserves_original_exception(self):
        future = Future()
        future.cancel()
        running, results, native, cancel = {future: 1}, {}, Mock(), Mock()
        with self.assertRaises(CancelledError):
            settle_batch({future}, running, results, None, cancel,
                         ready._collect, native, ready._native_action)
        self.assertEqual(running, {})
        self.assertEqual(results, {})
        native.assert_not_called()
        cancel.is_set.assert_not_called()

    def test_mock_futures_preserve_collect_and_after_native_calls(self):
        for count in (1, 2):
            futures = [Mock(spec=Future) for _ in range(count)]
            for index, future in enumerate(futures):
                future.exception.return_value = None
                future.result.return_value = index
            running = {future: index + 1 for index, future in enumerate(futures)}
            native = Mock(return_value=None)
            cancel, results = Mock(), {}
            cancel.is_set.return_value = False
            with patch.object(ready, "_native_call", native):
                self.assertEqual(settle_batch(set(futures), running, results, None, cancel,
                                             ready._collect, native, ready._native_action), (None, 0))
            names = [call.args[0] for call in native.call_args_list]
            self.assertNotIn("ccc_settle", names)
            self.assertEqual(names.count("ccc_after"), 1)
            self.assertEqual(names.count("ccc_collect"), int(count == 1))
            self.assertEqual(names.count("ccc_collect_actions"), int(count == 2))
            self.assertEqual(list(results.items()), [(i + 1, i) for i in range(count)])

    def test_run_ready_single_concurrent_and_error_drain_keep_terminal_action(self):
        for count, failed in ((1, False), (2, False), (2, True)):
            barrier, calls, error = Barrier(count), [], RuntimeError("worker")

            class Signal:
                def submit(self, pool, worker, lane, inputs):
                    return pool.submit(worker, lane, inputs)

                def wait_for(self, wait_fn, running, blocked):
                    done, _ = futures_wait(running)
                    return {min(done, key=running.__getitem__)} if failed else done

            def worker(lane, inputs):
                barrier.wait(timeout=5)
                if failed and lane == 1:
                    raise error
                return lane * 10

            def native(name, *args):
                calls.append((name, args))
                return packed_settle(*args) if name == "ccc_settle" else None

            cancel = Event()
            with self.subTest(count=count, failed=failed), patch.object(
                    ready, "ReviewSignal", Signal), patch.object(ready, "_native_call", native):
                if failed:
                    with self.assertRaises(RuntimeError) as raised:
                        ready.run_ready({1: [], 2: []}, {}, worker, cancel)
                    self.assertIs(raised.exception, error)
                    self.assertTrue(cancel.is_set())
                else:
                    self.assertEqual(ready.run_ready({i: [] for i in range(1, count + 1)},
                                                    {}, worker, cancel),
                                     [i * 10 for i in range(1, count + 1)])
            masks = [args[0] for name, args in calls if name == "ccc_settle"]
            self.assertEqual(masks, [1, 2] if failed else [(1 << count) - 1])
            self.assertNotIn("ccc_after", [name for name, _ in calls])
            self.assertIn("ccc_end", [name for name, _ in calls])
