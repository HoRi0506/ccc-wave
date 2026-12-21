"""Independent encoding and native ready-pick regression checks."""

import random
import unittest
from unittest import mock

import ready_queue


class IntSubclass(int):
    pass


class DictSubclass(dict):
    pass


class ListSubclass(list):
    pass


class SetSubclass(set):
    pass


def old_encode(deps, results, running):
    """Independent validation and the original generator-sum word packing."""
    if type(deps) is not dict or not 1 <= len(deps) <= 8:
        return None
    if type(results) is not dict or type(running) is not set:
        return None
    n = len(deps)

    def valid(lanes):
        return all(type(lane) is int and 1 <= lane <= n for lane in lanes)

    if not valid(deps) or not valid(results) or not valid(running):
        return None
    rows = [0] * 8
    for lane, preds in deps.items():
        if type(preds) not in (list, tuple) or not valid(preds):
            return None
        rows[lane - 1] = sum(1 << (p - 1) for p in set(preds))
    lo = sum(rows[i] << (8 * i) for i in range(4))
    hi = sum(rows[4 + i] << (8 * i) for i in range(4))
    done = sum(1 << (lane - 1) for lane in results)
    busy = sum(1 << (lane - 1) for lane in running)
    return n, rows, lo, hi, done, busy


def python_ready(deps, results, running):
    return [lane for lane in sorted(deps)
            if lane not in results and lane not in running
            and all(pred in results for pred in deps[lane])]


def native_model(name, n, lo, hi, done, busy):
    if name != "ccc_ready_pick":
        raise AssertionError(name)
    rows = [(word >> shift) & 255
            for word in (lo, hi) for shift in (0, 8, 16, 24)]
    ready = [i + 1 for i in range(n)
             if not (done | busy) & (1 << i) and rows[i] & done == rows[i]]
    mask = sum(1 << (lane - 1) for lane in ready)
    return (mask << 4) | (ready[0] if ready else 0)


def states():
    rng = random.Random(43891)
    for index in range(16000):
        n = index % 8 + 1
        deps = {}
        for lane in range(1, n + 1):
            preds = [rng.randint(1, n) for _ in range(rng.randrange(n + 2))]
            deps[lane] = tuple(preds) if index % 2 else preds
        done, busy = rng.getrandbits(n), rng.getrandbits(n)
        results = {lane: None for lane in deps if done & (1 << (lane - 1))}
        running = {lane for lane in deps if busy & (1 << (lane - 1))}
        yield deps, results, running


class ReadyEncodingTests(unittest.TestCase):
    def test_16000_states_against_old_encoding_and_python_selection(self):
        with mock.patch.object(ready_queue, "_native_call", native_model):
            for index, state in enumerate(states()):
                with self.subTest(index=index):
                    self.assertEqual(ready_queue._encode(*state), old_encode(*state))
                    ready = python_ready(*state)
                    expected = ready[0] if ready else None
                    self.assertEqual(ready_queue._native_next_ready(*state), expected)
                    self.assertEqual(ready_queue._next_ready(*state), expected)

    def test_every_byte_in_every_row_and_word_boundary(self):
        for position in range(8):
            for byte in range(256):
                deps = {lane: [] for lane in range(1, 9)}
                deps[position + 1] = [lane for lane in deps
                                      if byte & (1 << (lane - 1))] * 2
                with self.subTest(position=position, byte=byte):
                    encoded = ready_queue._encode(deps, {}, set())
                    self.assertEqual(encoded, old_encode(deps, {}, set()))
                    rows = [0] * 8
                    rows[position] = byte
                    self.assertEqual(ready_queue._dependency_rows(deps), (8, rows))
                    words = [0, 0]
                    words[position // 4] = byte << (8 * (position % 4))
                    self.assertEqual(encoded[2:4], tuple(words))
                    self.assertTrue(all(type(value) is int for value in encoded[2:]))

    def test_invalid_shapes_and_exact_lane_types(self):
        cases = [({}, {}, set()), ({i: [] for i in range(1, 10)}, {}, set()),
                 (DictSubclass({1: []}), {}, set()), ({1: []}, [], set()),
                 ({1: []}, DictSubclass(), set()), ({1: []}, {}, []),
                 ({1: []}, {}, SetSubclass()), ({1: ListSubclass()}, {}, set()),
                 ({1: set()}, {}, set()), ({1: None}, {}, set())]
        for bad in (-1, 0, 9, True, False, 1.0, IntSubclass(1), "1", None):
            deps = {lane: [] for lane in range(1, 9)}
            cases.extend([(dict(deps, **{}) , {bad: None}, set()),
                          (deps.copy(), {}, {bad})])
            preds = deps.copy()
            preds[1] = [bad]
            keys = deps.copy()
            del keys[1]
            keys[bad] = []
            cases.extend([(preds, {}, set()), (keys, {}, set())])
        call = mock.Mock(side_effect=AssertionError("native must not run"))
        with mock.patch.object(ready_queue, "_native_call", call):
            for index, state in enumerate(cases):
                with self.subTest(index=index):
                    self.assertIsNone(old_encode(*state))
                    self.assertIsNone(ready_queue._encode(*state))
                    self.assertIs(ready_queue._native_next_ready(*state),
                                  ready_queue._FALLBACK)
        call.assert_not_called()

    def test_nonstandard_states_keep_python_fallback(self):
        cases = [({0: [], 9: [0]}, {}, set()), ({True: [], 2: [True]}, {}, set()),
                 (DictSubclass({1: []}), {}, set()), ({1: ListSubclass()}, {}, set()),
                 ({1: set()}, {}, set()), ({1: []}, DictSubclass(), set()),
                 ({1: [], 2: [1.0]}, {True: None}, set()),
                 ({1: []}, {}, SetSubclass()), ({1: []}, {}, [])]
        call = mock.Mock(side_effect=AssertionError("native must not run"))
        with mock.patch.object(ready_queue, "_native_call", call):
            for state in cases:
                ready = python_ready(*state)
                self.assertEqual(ready_queue._next_ready(*state),
                                 ready[0] if ready else None)
            with self.assertRaises(TypeError):
                ready_queue._next_ready({1: None}, {}, set())
        call.assert_not_called()

    def test_dependency_and_state_mutations_are_revalidated(self):
        deps, results, running = {1: [], 2: [1]}, {}, set()
        with mock.patch.object(ready_queue, "_native_call", native_model):
            for change, expected in (
                    (lambda: None, 1), (lambda: deps[1].append(2), None),
                    (lambda: deps[1].clear(), 1), (lambda: deps[2].clear(), 1),
                    (lambda: results.update({1: None}), 2),
                    (lambda: running.add(2), None), (lambda: results.clear(), 1)):
                change()
                self.assertEqual(ready_queue._encode(deps, results, running),
                                 old_encode(deps, results, running))
                self.assertEqual(ready_queue._native_next_ready(deps, results, running),
                                 expected)
            deps[2].append(True)
            self.assertIsNone(ready_queue._encode(deps, results, running))
            self.assertIs(ready_queue._native_next_ready(deps, results, running),
                          ready_queue._FALLBACK)

    def test_full_native_mask_and_lowest_pick_are_validated(self):
        state = ({1: [], 2: [], 3: [1]}, {}, set())
        invalid = (None, True, False, -1, 0, 49.0, "49", IntSubclass(49),
                   (1 << 4) | 1, (7 << 4) | 1, (11 << 4) | 1,
                   (3 << 4), (3 << 4) | 2, (3 << 4) | 9, object())
        for packed in invalid:
            with self.subTest(packed=packed):
                with mock.patch.object(ready_queue, "_native_call", return_value=packed):
                    self.assertIs(ready_queue._native_next_ready(*state),
                                  ready_queue._FALLBACK)
                    self.assertEqual(ready_queue._next_ready(*state), 1)
        with mock.patch.object(ready_queue, "_native_call", return_value=49) as call:
            self.assertEqual(ready_queue._native_next_ready(*state), 1)
        call.assert_called_once_with("ccc_ready_pick", 3, 65536, 0, 0, 0)
        with mock.patch.object(ready_queue, "_native_call", return_value=0):
            self.assertIsNone(ready_queue._native_next_ready({1: [1]}, {}, set()))

    def test_native_failures_fall_back_but_interrupts_propagate(self):
        state = ({1: []}, {}, set())
        with mock.patch.object(ready_queue, "_native_call", None):
            self.assertEqual(ready_queue._next_ready(*state), 1)
        for error in (RuntimeError, OSError, TypeError):
            with mock.patch.object(ready_queue, "_native_call", side_effect=error):
                self.assertIs(ready_queue._native_next_ready(*state), ready_queue._FALLBACK)
                self.assertEqual(ready_queue._next_ready(*state), 1)
        with mock.patch.object(ready_queue, "_native_call", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                ready_queue._next_ready(*state)

    def test_real_native_export_against_16000_reference_states(self):
        call = ready_queue._native_call
        if call is None:
            self.skipTest("native adapter unavailable")
        probe = call("ccc_ready_pick", 1, 0, 0, 0, 0)
        if probe is None:
            self.skipTest("ccc_ready_pick export unavailable")
        self.assertIs(type(probe), int)
        self.assertEqual(probe, 17)
        for index, state in enumerate(states()):
            with self.subTest(index=index):
                encoded = ready_queue._encode(*state)
                self.assertEqual(encoded, old_encode(*state))
                n, _, lo, hi, done, busy = encoded
                ready = python_ready(*state)
                mask = sum(1 << (lane - 1) for lane in ready)
                packed = call("ccc_ready_pick", n, lo, hi, done, busy)
                self.assertIs(type(packed), int)
                self.assertEqual(packed, (mask << 4) | (ready[0] if ready else 0))


if __name__ == "__main__":
    unittest.main()
