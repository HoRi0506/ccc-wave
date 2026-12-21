"""Differential tests of lane encoding against the original implementation."""
from collections import OrderedDict
import random
import unittest
from unittest import mock

import lane_encoding
import ready_queue

def _ref_is_lane(value, n):
    return type(value) is int and 1 <= value <= n

def _ref_lane_mask(lanes, n):
    mask = 0
    for lane in lanes:
        if not _ref_is_lane(lane, n):
            return None
        mask |= 1 << (lane - 1)
    return mask

def _ref_dependency_rows(deps):
    if type(deps) is not dict:
        return None
    n = len(deps)
    if not 1 <= n <= 8:
        return None
    rows = [0] * 8
    for lane, preds in deps.items():
        if not _ref_is_lane(lane, n) or type(preds) not in (list, tuple):
            return None
        row = _ref_lane_mask(preds, n)
        if row is None:
            return None
        rows[lane - 1] = row
    return n, rows

def _ref_encode(deps, results, running_lanes):
    shape = _ref_dependency_rows(deps)
    if shape is None or type(results) is not dict or type(running_lanes) is not set:
        return None
    n, rows = shape
    done = _ref_lane_mask(results, n)
    busy = _ref_lane_mask(running_lanes, n)
    if done is None or busy is None:
        return None
    lo = rows[0] | (rows[1] << 8) | (rows[2] << 16) | (rows[3] << 24)
    hi = rows[4] | (rows[5] << 8) | (rows[6] << 16) | (rows[7] << 24)
    return n, rows, lo, hi, done, busy

# Trivial subclasses: equal to the builtin values but not of the exact type.
_Int, _List, _Tuple, _Set = (
    type("_Sub" + base.__name__, (base,), {}) for base in (int, list, tuple, set))

class _Hostile:
    """Hashable while building a container, then fails on any inspection."""

    armed = False

    def __hash__(self):
        if self.armed:
            raise AssertionError("foreign object was hashed")
        return 1000003

    def _fail(self, *_args):
        raise AssertionError("foreign object was inspected")

    __eq__ = __ne__ = __lt__ = __le__ = __gt__ = __ge__ = _fail
    __bool__ = __index__ = __int__ = __len__ = __iter__ = _fail

class _HostileMeta(type):
    __hash__ = type.__hash__

    def __eq__(cls, other):
        raise AssertionError("foreign type was compared")

class _ForeignPreds(metaclass=_HostileMeta):
    pass

def _chain(n, kind=tuple):
    return {lane: kind([lane - 1] if lane > 1 else []) for lane in range(1, n + 1)}

class LaneEncodingTest(unittest.TestCase):
    def check(self, deps, results, running):
        expected = _ref_encode(deps, results, running)
        actual = lane_encoding._encode(deps, results, running)
        # repr also separates bool from int, which compare equal.
        self.assertEqual(repr(actual), repr(expected))
        self.assertEqual(repr(lane_encoding._dependency_rows(deps)),
                         repr(_ref_dependency_rows(deps)))
        return actual

    def test_reexports_are_the_same_objects(self):
        for name in ("_MAX_NATIVE_LANES", "_dependency_rows", "_encode",
                     "_is_lane", "_lane_mask"):
            with self.subTest(name=name):
                self.assertIs(getattr(ready_queue, name), getattr(lane_encoding, name))
        self.assertEqual(ready_queue._MAX_NATIVE_LANES, 8)

    def test_ready_queue_encode_stays_patchable(self):
        native = mock.Mock()
        with mock.patch.object(ready_queue, "_native_call", native), \
                mock.patch.object(ready_queue, "_encode", return_value=None) as encode:
            self.assertEqual(ready_queue._next_ready({1: ()}, {}, set()), 1)
        encode.assert_called_once_with({1: ()}, {}, set())
        native.assert_not_called()

    def test_exact_layout(self):
        self.assertEqual(
            self.check(_chain(8), {1: "a", 2: "b"}, {3}),
            (8, [0, 1, 2, 4, 8, 16, 32, 64], 0x04020100, 0x40201008, 0b11, 0b100))

    def test_chains_at_every_size_and_step(self):
        for kind in (list, tuple):
            for n in range(10):
                deps = _chain(n, kind)
                for finished in range(n + 1):
                    results = {lane: None for lane in range(1, finished + 1)}
                    running = {finished + 1} if finished < n else set()
                    with self.subTest(kind=kind, n=n, finished=finished):
                        encoded = self.check(deps, results, running)
                        self.assertEqual(encoded is not None, 1 <= n <= 8)

    def test_random_valid_states_with_duplicates_and_any_key_order(self):
        rng = random.Random(1729)
        for _ in range(1500):
            n = rng.randint(1, 8)
            lanes = list(range(1, n + 1))
            rng.shuffle(lanes)
            deps = {lane: rng.choice((list, tuple))(
                rng.choices(lanes, k=rng.randint(0, 10))) for lane in lanes}
            results = {lane: object() for lane in lanes if rng.random() < 0.4}
            running = {lane for lane in lanes if rng.random() < 0.3}
            self.assertIsNotNone(self.check(deps, results, running))

    def test_random_unusual_states(self):
        rng = random.Random(4104)
        odd = (0, -1, 9, 1 << 80, True, False, 1.0, "1", None, _Int(1), (1,))
        rejected = 0
        for _ in range(3000):
            n = rng.randint(1, 8)

            def pick():
                return rng.choice(odd) if rng.random() < 0.04 else rng.randint(1, n)

            deps = {lane if rng.random() > 0.03 else rng.choice(odd):
                    [pick() for _ in range(rng.randint(0, 3))]
                    for lane in range(1, n + 1)}
            results = {pick(): None for _ in range(rng.randint(0, 3))}
            running = {pick() for _ in range(rng.randint(0, 2))}
            rejected += self.check(deps, results, running) is None
        self.assertGreater(rejected, 0)
        self.assertLess(rejected, 3000)

    def test_unusual_containers_are_rejected(self):
        good = {1: (), 2: (1,)}
        cases = [(deps, {}, set()) for deps in (
            None, [], {}, OrderedDict(good), {1: (), 3: (1,)}, {0: (), 1: ()})]
        cases += [({1: (), 2: preds}, {}, set()) for preds in (
            None, 1, "", "1", {1}, {1: 0}, frozenset(), range(1, 2),
            _List(), _List([1]), _Tuple(), _Tuple((1,)))]
        cases += [(good, results, set()) for results in (
            None, [], {1}, OrderedDict(), OrderedDict({1: 0}), {3: 0})]
        cases += [(good, {}, running) for running in (
            None, [], {}, frozenset(), frozenset({1}), _Set(), _Set({1}), {3})]
        for case in cases:
            with self.subTest(case=case):
                self.assertIsNone(self.check(*case))

    def test_foreign_objects_are_never_inspected(self):
        hostile = _Hostile()
        cases = [
            ({hostile: ()}, {}, set()),
            ({1: hostile}, {}, set()),
            ({1: _ForeignPreds()}, {}, set()),
            ({1: [hostile]}, {}, set()),
            ({1: (1, hostile)}, {}, set()),
            ({1: ()}, {hostile: None}, set()),
            ({1: ()}, {}, {hostile}),
            (hostile, {}, set()),
            ({1: ()}, hostile, set()),
            ({1: ()}, {}, hostile),
        ]
        hostile.armed = True
        for index, case in enumerate(cases):
            with self.subTest(index=index):
                self.assertIsNone(lane_encoding._encode(*case))
        # Result values are opaque: they are accepted without inspection.
        self.assertEqual(lane_encoding._encode({1: ()}, {1: hostile}, set())[4], 1)

    def test_mutations_are_seen_on_every_call(self):
        deps, results, running = _chain(4, list), {}, set()
        preds = deps[4]
        steps = (
            (lambda: preds.append(1), True),
            (lambda: preds.append(True), False),
            (lambda: preds.pop(), True),
            (lambda: preds.clear(), True),
            (lambda: preds.append(5), False),
            (lambda: deps.update({5: ()}), True),
            (lambda: deps.update({5: None}), False),
            (lambda: deps.update({5: [4]}), True),
            (lambda: results.update({1: None}), True),
            (lambda: running.add(2), True),
            (lambda: running.add(6), False),
            (lambda: running.discard(6), True),
            (lambda: results.update({"x": None}), False),
            (lambda: results.pop("x"), True),
            (lambda: deps.pop(5), False),
            (lambda: preds.clear(), True),
        )
        self.assertIsNotNone(self.check(deps, results, running))
        for index, (mutate, valid) in enumerate(steps):
            mutate()
            with self.subTest(step=index):
                self.assertEqual(self.check(deps, results, running) is not None, valid)

    def test_returned_rows_are_fresh_and_inputs_unchanged(self):
        deps, results, running = _chain(3, list), {1: "a"}, {2}
        first = lane_encoding._encode(deps, results, running)
        first[1][0] = 255
        self.check(deps, results, running)
        self.assertEqual((deps, results, running), (_chain(3, list), {1: "a"}, {2}))

    def test_lane_mask_and_is_lane_match_reference(self):
        values = (None, True, 0, -1, 1, 8, 9, 12, 1.0, "1", _Int(1))
        for n in (1, 8, 12):
            for value in values:
                with self.subTest(n=n, value=value):
                    self.assertIs(lane_encoding._is_lane(value, n), _ref_is_lane(value, n))
                    self.assertEqual(lane_encoding._lane_mask([1, value], n),
                                     _ref_lane_mask([1, value], n))
        self.assertEqual(lane_encoding._lane_mask(iter((2, 2, 1)), 2), 3)
        self.assertEqual(lane_encoding._lane_mask((), 8), 0)

if __name__ == "__main__":
    unittest.main()
