"""Reuse of settled state between NextBatch and real DispatchBatch callbacks."""
import unittest

from dispatch_batch import DispatchBatch
from next_batch import NextBatch


def ready_mask(n, rows, done, busy):
    return sum(1 << i for i in range(n)
               if not (done | busy) >> i & 1 and not rows[i] & ~done)


def lowest(mask):
    return (mask & -mask).bit_length()


def settled_word(finished):
    lanes = [i + 1 for i in range(8) if finished >> i & 1]
    order = sum(lane << 4 * i for i, lane in enumerate(lanes))
    return order | finished << 8 | 1 << 22


class FakeNative:
    """Correct native model; the hooks can replace individual replies."""

    def __init__(self):
        self.calls = []
        self.settle_hook = self.pair_hook = lambda word: word

    @staticmethod
    def pair(n, lo, hi, done, busy):
        packed = lo | hi << 32
        rows = [packed >> 8 * i & 0xFF for i in range(n)]
        mask = ready_mask(n, rows, done, busy)
        second = 0 if busy else lowest(mask & (mask - 1))
        return mask << 8 | second << 4 | lowest(mask)

    def __call__(self, name, *args):
        self.calls.append((name, args))
        if name == "ccc_settle":
            return settled_word(args[0])
        if name == "ccc_dispatch_pair":
            return self.pair_hook(self.pair(*args))
        if name != "ccc_settle_next":
            raise AssertionError(name)
        n, lo, hi, done, lanes = args
        busy, finished = lanes & 0xFF, lanes >> 8
        pair = self.pair(n, lo, hi, done | finished, busy ^ finished)
        return self.settle_hook(settled_word(finished) | pair << 24)

    def names(self):
        return [name for name, _ in self.calls]


class Run:
    """Minimal scheduler loop that counts the injected callbacks."""

    def __init__(self, deps):
        self.deps, self.results, self.running = deps, {}, {}
        self.encodes = self.checks = self.fallbacks = 0
        self.wrap = tuple  # Replaced to return nonplain encodings.
        self.native = FakeNative()
        self.bridge = NextBatch(self.native, self.encode, self.consistent,
                                self.deps, self.results, self.running)

    def encode(self, deps, results, lanes):
        self.encodes += 1
        names = list(deps)
        rows = tuple(sum(1 << names.index(d) for d in deps[name]) for name in names)
        packed = sum(row << 8 * i for i, row in enumerate(rows))
        done = sum(1 << i for i, name in enumerate(names) if name in results)
        busy = sum(1 << (lane - 1) for lane in lanes)
        return self.wrap((len(names), rows, packed & 0xFFFFFFFF, packed >> 32, done, busy))

    def consistent(self, mask, n, rows, done, busy, first):
        self.checks += 1
        return mask == ready_mask(n, rows, done, busy) and first == lowest(mask)

    def fallback(self, deps, results, lanes):
        self.fallbacks += 1
        names = list(deps)
        for lane, name in enumerate(names, 1):
            if (name not in results and lane not in lanes
                    and all(dep in results for dep in deps[name])):
                return lane
        return None

    def dispatch(self):
        batch = DispatchBatch(self.encode, self.bridge, self.consistent, self.fallback)
        picked = []
        while len(self.running) < 2:
            lane = batch.next_lane(self.deps, self.results, set(self.running.values()))
            if lane is None:
                break
            self.running[list(self.deps)[lane - 1]] = lane
            picked.append(lane)
        return picked

    def settle(self, finished):
        word = self.bridge("ccc_settle", finished, 0, 0)
        for name, lane in list(self.running.items()):
            if finished >> (lane - 1) & 1:
                self.results[name] = "ok"
                del self.running[name]
        return word


class BatchReuseTest(unittest.TestCase):
    def test_chain_neither_encodes_at_settlement_nor_decodes_twice(self):
        run = Run({str(i): [str(i - 1)] if i else [] for i in range(8)})
        for lane in range(1, 9):
            self.assertEqual(run.dispatch(), [lane])
            before = run.encodes
            self.assertEqual(run.settle(1 << (lane - 1)), settled_word(1 << (lane - 1)))
            self.assertEqual(run.encodes, before)
        self.assertEqual(run.dispatch(), [])
        self.assertEqual(run.native.names(),
                         ["ccc_dispatch_pair"] + ["ccc_settle_next"] * 8)
        # Two fresh encodes per submitting batch, plus the final empty plan.
        self.assertEqual(run.encodes, 17)
        self.assertEqual(run.checks, 9)  # One verification per native pair.
        self.assertEqual(run.fallbacks, 0)

    def test_two_lanes_reuse_after_partial_and_full_settlement(self):
        for finished, expected in ((1, [3]), (2, []), (3, [3])):
            with self.subTest(finished=finished):
                run = Run({"a": [], "b": [], "c": ["a"]})
                self.assertEqual(run.dispatch(), [1, 2])
                self.assertEqual(run.settle(finished), settled_word(finished))
                self.assertEqual(run.dispatch(), expected)
                self.assertEqual(run.native.names(),
                                 ["ccc_dispatch_pair", "ccc_settle_next"])

    def test_changed_dependencies_reject_the_prediction(self):
        for before_settle in (True, False):
            with self.subTest(before_settle=before_settle):
                run = Run({"a": [], "b": ["a"], "c": ["b"]})
                self.assertEqual(run.dispatch(), [1])
                changed = {"b": ["c"], "c": ["a"]}
                if before_settle:
                    run.deps.update(changed)
                self.assertEqual(run.settle(1), settled_word(1))
                run.deps.update(changed)
                self.assertEqual(run.dispatch(), [3])
                self.assertEqual(run.native.names()[-1], "ccc_dispatch_pair")

    def test_nonplain_encodings_never_reuse_the_prediction(self):
        equal = {"__eq__": lambda self, other: True}
        Tuple, Int = type("T", (tuple,), equal), type("I", (int,), equal)
        wraps = {"container": Tuple, "rows": lambda e: (e[0], Tuple(e[1])) + e[2:],
                 "row": lambda e: (e[0], tuple(map(Int, e[1]))) + e[2:]}
        for label, wrap in wraps.items():
            with self.subTest(label):
                run = Run({"a": [], "b": ["a"], "c": ["b"]})
                run.wrap = wrap
                self.assertEqual(run.dispatch(), [1])
                self.assertEqual(run.settle(1), settled_word(1))
                run.deps.update({"b": ["c"], "c": ["a"]})
                self.assertEqual(run.dispatch(), [3])
                self.assertEqual(run.native.names()[-1], "ccc_dispatch_pair")

    def test_changed_results_or_running_reject_the_prediction(self):
        for field in ("results", "running"):
            with self.subTest(field=field):
                run = Run({"a": [], "b": ["a"], "c": ["a"]})
                run.dispatch()
                run.settle(1)
                getattr(run, field)["b"] = 2
                self.assertEqual(run.dispatch(), [3])
                self.assertEqual(run.native.names()[-1], "ccc_dispatch_pair")

    def test_malformed_fused_reply_uses_legacy_settlement(self):
        def fail(_word):
            raise OSError("missing export")

        hooks = {
            "none": lambda word: None,
            "bool": lambda word: True,
            "negative": lambda word: -1,
            "too wide": lambda word: word | 1 << 40,
            "wrong settlement": lambda word: word ^ 1,
            "wrong pair": lambda word: word ^ 1 << 24,
            "raises": fail,
        }
        for label, hook in hooks.items():
            with self.subTest(label):
                run = Run({"a": [], "b": ["a"]})
                run.dispatch()
                run.native.settle_hook = hook
                self.assertEqual(run.settle(1), settled_word(1))
                self.assertEqual(run.dispatch(), [2])
                self.assertEqual(run.native.names(), [
                    "ccc_dispatch_pair", "ccc_settle_next", "ccc_settle",
                    "ccc_dispatch_pair"])

    def test_malformed_pair_falls_back_and_is_not_trusted(self):
        for reply in (None, True, -1, 0x122):
            with self.subTest(reply=reply):
                run = Run({"a": [], "b": ["a"]})
                run.native.pair_hook = lambda word, reply=reply: reply
                self.assertEqual(run.dispatch(), [1])
                self.assertGreater(run.fallbacks, 0)
                before = run.encodes
                self.assertEqual(run.settle(1), settled_word(1))
                self.assertEqual(run.encodes, before + 1)

    def test_prior_is_consumed_by_one_settlement(self):
        run = Run({"a": [], "b": [], "c": ["a"]})
        run.dispatch()
        before = run.encodes
        run.settle(1)
        self.assertEqual(run.encodes, before)
        self.assertEqual(run.settle(2), settled_word(2))
        self.assertEqual(run.encodes, before + 1)
        name, args = run.native.calls[-1]
        self.assertEqual((name, args[3]), ("ccc_settle_next", 1))

    def test_invalid_running_lanes_skip_speculation(self):
        for running in ({"a": True}, {"a": 0}, {"a": 3}, {"a": "1"},
                        {"a": 1, "b": 1}, {}):
            with self.subTest(running=running):
                run = Run({"a": [], "b": ["a"]})
                run.dispatch()
                run.running.clear()
                run.running.update(running)
                self.assertEqual(run.bridge("ccc_settle", 1, 0, 0), settled_word(1))
                self.assertEqual(run.native.names(),
                                 ["ccc_dispatch_pair", "ccc_settle"])

    def test_direct_calls_still_encode_and_consume_the_cached_pair(self):
        run = Run({"a": [], "b": ["a"]})
        run.running["a"] = 1
        self.assertEqual(run.settle(1), settled_word(1))
        self.assertEqual(run.encodes, 1)
        n, _, lo, hi, done, busy = run.encode(run.deps, run.results, set())
        args = (n, lo, hi, done, busy)
        for calls in (1, 2):  # The first is cached, the second reaches native.
            self.assertEqual(run.bridge("ccc_dispatch_pair", *args),
                             FakeNative.pair(*args))
            self.assertEqual(len(run.native.calls), calls)
        run.bridge._cached = (args, -1, None, None)  # Equal but inexact integers must miss.
        self.assertNotEqual(run.bridge("ccc_dispatch_pair", n, lo, hi, done == 1, busy), -1)

    def test_missing_native_falls_back(self):
        run = Run({"a": []})
        run.bridge = NextBatch(None, run.encode, run.consistent,
                               run.deps, run.results, run.running)
        self.assertEqual(run.dispatch(), [1])
        self.assertGreater(run.fallbacks, 0)
        self.assertIsNone(run.bridge("ccc_settle", 1, 0, 0))
