"""Behavioral checks for the optional settlement-to-dispatch bridge."""
from concurrent.futures import Future
from contextlib import nullcontext
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

import ready_queue as queue
from dispatch_batch import DispatchBatch
from next_batch import NextBatch
from settle_batch import settle_batch


def settlement(mask):
    lanes = [lane for lane in range(1, 9) if mask & (1 << (lane - 1))]
    return (1 << 22) | (mask << 8) | sum(lane << (4 * i) for i, lane in enumerate(lanes))


def pair(n, lo, hi, done, busy):
    ready = []
    for i in range(n):
        row = ((lo if i < 4 else hi) >> (8 * (i % 4))) & 255
        if not (done | busy) & (1 << i) and row & ~done == 0:
            ready.append(i + 1)
    picks = ready[:2 - bin(busy).count("1")]
    return (sum(1 << (lane - 1) for lane in ready) << 8
            | (picks[0] if picks else 0) | (picks[1] << 4 if len(picks) > 1 else 0))


def native_reply(name, *args):
    if name == "ccc_settle_next":
        n, lo, hi, done, word = args
        busy, finished = word & 255, word >> 8
        return settlement(finished) | (pair(n, lo, hi, done | finished, busy ^ finished) << 24)
    if name == "ccc_settle":
        finished, failed, prior = args
        return settlement(finished) if not failed and not prior else None
    if name == "ccc_dispatch_pair":
        return pair(*args)
    if name == "ccc_collect":
        return 1 if not args[0] else 0 if args[1] else 2
    if name == "ccc_after":
        return 2 if args[0] else args[1]
    if name == "ccc_end":
        return 3 if args[0] else 2 if args[1] else args[2]
    return None


class NextBatchTests(TestCase):
    def build(self, deps=None, lanes=(1,), accepted=None, native=None):
        deps = {1: (), 2: (1,), 3: (1,)} if deps is None else deps
        results, running = dict(accepted or {}), {}
        for lane in lanes:
            future = Future()
            future.set_result(lane)
            running[future] = lane
        native = Mock(side_effect=native_reply) if native is None else native
        bridge = NextBatch(native, queue._encode, queue._mask_is_consistent,
                           deps, results, running)
        return bridge, native, deps, results, running

    def complete(self, running, results, finished):
        for future, lane in list(running.items()):
            if finished & (1 << (lane - 1)):
                results[running.pop(future)] = future.result()

    def dispatch_args(self, deps, results, running):
        n, _, lo, hi, done, busy = queue._encode(deps, results, set(running.values()))
        return n, lo, hi, done, busy

    def test_one_two_and_lane_eight_completions(self):
        cases = [({1: (), 2: (1,), 3: (1,)}, (1,), 1, {}, 0x632),
                 (dict.fromkeys(range(1, 5), ()), (1, 2), 1, {}, 0xc03),
                 (dict.fromkeys(range(1, 5), ()), (1, 2), 3, {}, 0xc43),
                 (dict.fromkeys(range(1, 9), ()), (7, 8), 192,
                  {lane: lane for lane in range(1, 7)}, 0)]
        for deps, lanes, finished, accepted, expected in cases:
            with self.subTest(lanes=lanes, finished=finished):
                bridge, native, deps, results, running = self.build(deps, lanes, accepted)
                self.assertEqual(bridge("ccc_settle", finished, 0, 0), settlement(finished))
                self.complete(running, results, finished)
                args = self.dispatch_args(deps, results, running)
                self.assertEqual(bridge("ccc_dispatch_pair", *args), expected)
                self.assertEqual(native.call_count, 1)
                self.assertEqual(bridge("ccc_dispatch_pair", *args), expected)
                self.assertEqual(native.call_count, 2)

    def test_dispatch_batch_reuses_both_verified_picks(self):
        bridge, native, deps, results, running = self.build()
        bridge("ccc_settle", 1, 0, 0)
        self.complete(running, results, 1)
        fallback = Mock(side_effect=AssertionError("unexpected fallback"))
        batch = DispatchBatch(queue._encode, bridge, queue._mask_is_consistent, fallback)
        self.assertEqual(batch.next_lane(deps, results, set()), 2)
        self.assertEqual(batch.next_lane(deps, results, {2}), 3)
        self.assertEqual(native.call_count, 1)

    def test_every_malformed_field_delegates_without_caching(self):
        good = settlement(1) | (0x632 << 24)
        malformed = [None, -1, True, 1 << 40]
        malformed += [good ^ (1 << bit) for bit in (0, 8, 16, 20, 22, 24, 28, 32, 39)]
        for value in malformed:
            with self.subTest(value=value):
                def reply(name, *args):
                    return value if name == "ccc_settle_next" else native_reply(name, *args)
                bridge, native, deps, results, running = self.build(native=Mock(side_effect=reply))
                self.assertEqual(bridge("ccc_settle", 1, 0, 0), settlement(1))
                self.assertEqual([call.args[0] for call in native.call_args_list],
                                 ["ccc_settle_next", "ccc_settle"])
                self.complete(running, results, 1)
                bridge("ccc_dispatch_pair", *self.dispatch_args(deps, results, running))
                self.assertEqual(native.call_count, 3)

    def test_fused_exception_delegates(self):
        def reply(name, *args):
            if name == "ccc_settle_next":
                raise RuntimeError("optional export unavailable")
            return native_reply(name, *args)
        bridge, native, _, _, _ = self.build(native=Mock(side_effect=reply))
        self.assertEqual(bridge("ccc_settle", 1, 0, 0), settlement(1))
        self.assertEqual(native.call_count, 2)

    def test_stale_pair_is_discarded_after_mismatch_or_error(self):
        for intervening in (("ccc_dispatch_pair", 3, 0x010100, 0, 1, 2),
                            ("ccc_settle", 1, 1, 0),
                            ("ccc_settle", 1, 0, 1)):
            with self.subTest(intervening=intervening):
                bridge, native, deps, results, running = self.build()
                bridge("ccc_settle", 1, 0, 0)
                self.complete(running, results, 1)
                bridge(*intervening)
                bridge("ccc_dispatch_pair", *self.dispatch_args(deps, results, running))
                self.assertEqual(native.call_count, 3)

    def test_nonplain_containers_and_flags_do_not_probe_encoding(self):
        class Unusual(dict):
            pass
        encode = Mock(side_effect=AssertionError("unexpected encoding probe"))
        for deps, results, running in ((Unusual(), {}, {}), ({}, Unusual(), {}),
                                       ({}, {}, Unusual())):
            native = Mock(return_value=None)
            bridge = NextBatch(native, encode, queue._mask_is_consistent,
                               deps, results, running)
            bridge("ccc_settle", 1, 0, 0)
            native.assert_called_once_with("ccc_settle", 1, 0, 0)
        bridge = NextBatch(Mock(return_value=None), encode, queue._mask_is_consistent, {}, {}, {})
        for args in ((True, 0, 0), (1, False, 0), (1, 0, True), (1, 1, 0), (1, 0, 1)):
            bridge("ccc_settle", *args)
        absent = NextBatch(None, encode, queue._mask_is_consistent, {}, {}, {})
        self.assertIsNone(absent("ccc_settle", 1, 0, 0))
        encode.assert_not_called()

    def test_invalid_plain_states_delegate(self):
        for deps, lanes, accepted, finished in (
                ({1: ()}, (1,), {}, 0), ({1: ()}, (1,), {}, 2),
                ({1: ()}, (1,), {}, 256), ({1: ()}, (1,), {1: 1}, 1),
                ({1: ()}, (1, 1), {}, 1), ({1: ()}, (), {}, 1),
                ({1: (2,)}, (1,), {}, 1), ({1: ()}, (True,), {}, 1),
                (dict.fromkeys(range(1, 4), ()), (1, 2, 3), {}, 1)):
            bridge, native, _, _, _ = self.build(deps, lanes, accepted)
            bridge("ccc_settle", finished, 0, 0)
            self.assertEqual([call.args[0] for call in native.call_args_list], ["ccc_settle"])

    def test_cancellation_is_checked_after_successful_settlement(self):
        bridge, native, _, results, running = self.build()
        cancel = Event()
        cancel.set()
        collect = Mock(side_effect=AssertionError("unexpected collect"))
        action = Mock(side_effect=AssertionError("unexpected after call"))
        self.assertEqual(settle_batch(set(running), running, results, None, cancel,
                                      collect, bridge, action), (None, 1))
        self.assertEqual(results, {1: 1})
        self.assertFalse(running)
        self.assertEqual(native.call_count, 1)

    def test_runs_scope_fallback_cancellation_and_error(self):
        for scoped, mode in ((False, "ok"), (True, "ok"),
                             (True, "cancel"), (True, "error")):
            with self.subTest(scoped=scoped, mode=mode):
                cancel, submitted = Event(), []
                native = Mock(side_effect=native_reply)
                def worker(lane, inputs):
                    submitted.append(lane)
                    if mode == "cancel":
                        cancel.set()
                    if mode == "error":
                        raise ValueError("worker failed")
                    return lane
                def state(*flags):
                    return 0 if scoped and flags == (0, 0, 0) else None
                with patch.object(queue, "_native_call", native), \
                        patch.object(queue.dispatch_rules, "scope", return_value=nullcontext()), \
                        patch.object(queue.dispatch_rules, "state", side_effect=state):
                    if mode == "ok":
                        self.assertEqual(queue.run_ready({1: (), 2: (1,)}, {}, worker, cancel), [1, 2])
                    else:
                        error = ValueError if mode == "error" else RuntimeError
                        with self.assertRaises(error):
                            queue.run_ready({1: (), 2: (1,)}, {}, worker, cancel)
                        self.assertEqual(submitted, [1])
                fused = [call for call in native.call_args_list if call.args[0] == "ccc_settle_next"]
                self.assertEqual(len(fused), 2 if scoped and mode == "ok" else
                                 1 if scoped and mode == "cancel" else 0)
