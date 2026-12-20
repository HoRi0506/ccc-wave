"""Capacity-hinted scatter results of phase_filter.select."""

from array import array
import ctypes
import itertools
import operator
import unittest
from unittest import mock

import phase_filter

UNAVAILABLE = object()
_BASE = [ctypes.c_char_p, ctypes.c_int64, ctypes.c_int64]


def _copy_span(kept, frames, start, stop):
    kept.extend(frames[start:stop])


def _frames(count):
    pool = [object() for _ in range(7)]
    return [pool[i % len(pool)] for i in range(count)]


def _scatter(dropped, step=4, start=0):
    return array("H", [start + i * step for i in range(dropped)] + [0xFFFF])


def _expected(frames, indices):
    gone = set(indices[:-1])
    return [f for i, f in enumerate(frames) if i not in gone]


class FakeKeep:
    def __init__(self, status=None, tamper=None, error=None):
        self.argtypes = _BASE + [ctypes.c_void_p]
        self.restype = ctypes.c_int64
        self.status = status
        self.tamper = tamper
        self.error = error
        self.calls = 0

    def __call__(self, packed, size, count, address):
        self.calls += 1
        if self.error is not None:
            raise self.error
        idx = array("H")
        idx.frombytes(packed[:size])
        mask = (ctypes.c_ubyte * count).from_address(address)
        for i in range(count):
            mask[i] = 1
        for pos in idx[:-1]:
            mask[pos] = 0
        if self.tamper is not None:
            self.tamper(mask)
        return len(idx) - 1 if self.status is None else self.status


class FakeIndices:
    def __init__(self, status=None):
        self.argtypes = list(_BASE)
        self.restype = ctypes.c_int64
        self.status = status
        self.calls = 0

    def __call__(self, packed, size, count):
        self.calls += 1
        idx = array("H")
        idx.frombytes(packed[:size])
        if self.status is not None:
            return self.status
        return (idx[0] << 32) | (idx[-2] + 1)


class PhaseCapacityTest(unittest.TestCase):
    def _run(self, frames, indices, functions):
        original = phase_filter._KeptFrames.__len__
        seen = []

        def spy(obj):
            value = original(obj)
            seen.append(value)
            return value

        with mock.patch.object(phase_filter._KeptFrames, "__len__", spy):
            result = phase_filter.select(frames, indices, functions, ctypes,
                                         _copy_span, UNAVAILABLE)
        return result, seen

    def _assert_same(self, result, expected):
        self.assertIs(type(result), list)
        self.assertEqual(len(result), len(expected))
        self.assertTrue(all(a is b for a, b in zip(result, expected)))

    def test_presized_matches_compress(self):
        frames = _frames(1200)
        indices = _scatter(300)
        self.assertLess(indices[-2], len(frames))
        fake = FakeKeep()
        result, seen = self._run(frames, indices,
                                 {phase_filter._KEEP_EXPORT: fake})
        self._assert_same(result, _expected(frames, indices))
        self.assertEqual(len(result), 900)
        self.assertTrue(seen)
        self.assertTrue(all(value == 900 for value in seen))
        self.assertEqual(fake.calls, 1)

    def test_boundaries(self):
        cases = [(1023, 255, False), (1024, 255, True),
                 (1025, 255, True), (1024, 254, False)]
        for count, dropped, presized in cases:
            with self.subTest(count=count, dropped=dropped):
                frames = _frames(count)
                indices = _scatter(dropped)
                self.assertLess(indices[-2], count)
                fake = FakeKeep()
                result, seen = self._run(frames, indices,
                                         {phase_filter._KEEP_EXPORT: fake})
                self._assert_same(result, _expected(frames, indices))
                self.assertEqual(len(result), count - dropped)
                self.assertEqual(fake.calls, 1)
                if presized:
                    self.assertTrue(seen)
                    self.assertTrue(all(v == count - dropped for v in seen))
                else:
                    self.assertEqual(seen, [])

    def test_other_types_keep_old_path(self):
        class Frames(list):
            pass

        base = _frames(1200)
        indices = _scatter(300)
        for frames in (tuple(base), Frames(base)):
            with self.subTest(kind=type(frames).__name__):
                fake = FakeKeep()
                result, seen = self._run(frames, indices,
                                         {phase_filter._KEEP_EXPORT: fake})
                self._assert_same(result, _expected(base, indices))
                self.assertEqual(len(result), 900)
                self.assertEqual(seen, [])
                self.assertEqual(fake.calls, 1)

    def test_kept_frames_type(self):
        frames = _frames(10)
        mask = bytearray([1, 0] * 5)
        kept = phase_filter._KeptFrames(frames, mask, 5)
        self.assertEqual(len(kept), 5)
        self.assertEqual(operator.length_hint(kept), 5)
        self.assertIs(type(iter(kept)), itertools.compress)
        self._assert_same(list(kept), frames[::2])
        self.assertFalse(hasattr(kept, "__dict__"))
        with self.assertRaises(AttributeError):
            kept.extra = 1

    def test_rejects_bad_masks(self):
        def swap(mask):
            mask[0], mask[1] = 1, 0

        def two(mask):
            mask[1] = 2

        def ones(mask):
            for pos in range(0, 1200, 4):
                mask[pos] = 1

        fakes = [FakeKeep(status=299), FakeKeep(status=301),
                 FakeKeep(status=-1), FakeKeep(tamper=swap),
                 FakeKeep(tamper=two), FakeKeep(tamper=ones)]
        for fake in fakes:
            with self.subTest(status=fake.status, tamper=fake.tamper):
                frames = _frames(1200)
                indices = _scatter(300)
                self.assertLess(indices[-2], len(frames))
                result, seen = self._run(frames, indices,
                                         {phase_filter._KEEP_EXPORT: fake})
                self.assertIs(result, UNAVAILABLE)
                self.assertEqual(seen, [])
                self.assertEqual(fake.calls, 1)

    def test_exception_propagates(self):
        fake = FakeKeep(error=RuntimeError("native"))
        with self.assertRaises(RuntimeError):
            self._run(_frames(1200), _scatter(300),
                      {phase_filter._KEEP_EXPORT: fake})
        self.assertEqual(fake.calls, 1)

    def test_unsupported_paths(self):
        frames = _frames(1200)
        indices = _scatter(300)
        self.assertLess(indices[-2], len(frames))
        fake = FakeKeep()
        keep = {phase_filter._KEEP_EXPORT: fake}
        cases = [(list(indices), keep), (array("I", indices), keep),
                 (indices, None), (indices, {}),
                 (indices, {phase_filter._INDICES_EXPORT: FakeIndices()})]
        for given, functions in cases:
            with self.subTest(functions=functions):
                result, seen = self._run(frames, given, functions)
                self.assertIs(result, NotImplemented)
                self.assertEqual(seen, [])
        self.assertEqual(fake.calls, 0)
        wrong = FakeKeep()
        wrong.restype = ctypes.c_int32
        result, seen = self._run(frames, indices,
                                 {phase_filter._KEEP_EXPORT: wrong})
        self.assertIs(result, UNAVAILABLE)
        self.assertEqual((seen, wrong.calls), ([], 0))
        contiguous = array("H", list(range(100, 400)) + [0xFFFF])
        result, seen = self._run(frames, contiguous, keep)
        self.assertIs(result, NotImplemented)
        self.assertEqual((seen, fake.calls), ([], 0))

    def test_contiguous_path_unchanged(self):
        frames = _frames(1200)
        indices = array("H", list(range(100, 400)) + [0xFFFF])
        fake = FakeIndices()
        result, seen = self._run(frames, indices,
                                 {phase_filter._INDICES_EXPORT: fake})
        self._assert_same(result, frames[:100] + frames[400:])
        self.assertEqual(len(result), 900)
        self.assertEqual((seen, fake.calls), ([], 1))
        bad = FakeIndices(status=(100 << 32) | 399)
        result, seen = self._run(frames, indices,
                                 {phase_filter._INDICES_EXPORT: bad})
        self.assertIs(result, UNAVAILABLE)
        self.assertEqual((seen, bad.calls), ([], 1))


if __name__ == "__main__":
    unittest.main()
