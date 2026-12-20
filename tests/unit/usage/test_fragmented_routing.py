"""Routing tests for scattered commentary chains and the native keep mask."""

from array import array
import ctypes
import importlib
import operator
from pathlib import Path
import sys
import unittest
from unittest import mock

_USAGE = Path(__file__).resolve().parents[3] / "wave" / "usage"
_NAMES = ("message_phase", "phase_filter")
_MESSAGE = "ccc_message_phase"
_INDICES = "ccc_phase_indices"
_KEEP = "ccc_phase_keep"
_PAIR = (ctypes.c_char_p, ctypes.c_int64)
_TRIPLE = _PAIR + (ctypes.c_int64,)
_KEEP_ARGS = _TRIPLE + (ctypes.c_void_p,)


def _load():
    """Import the flat modules, then restore sys.path and sys.modules."""
    saved_path = list(sys.path)
    location = str(_USAGE)
    cached = location in sys.path_importer_cache
    saved = {name: sys.modules.pop(name, None) for name in _NAMES}
    sys.path.insert(0, location)
    try:
        return tuple(importlib.import_module(name) for name in _NAMES)
    finally:
        sys.path[:] = saved_path
        if not cached:
            sys.path_importer_cache.pop(location, None)
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


message_phase, phase_filter = _load()


def _decode(data, size):
    indices = array("H")
    indices.frombytes(data[:size])
    return indices


def _message_status(tags, length):
    if tags.count(0) == length:
        return 0
    if tags[-1] == 2 and tags.count(1) == length - 1:
        return length
    return -2


def _indices_status(data, size, frames):
    indices = _decode(data, size)
    return (indices[0] << 32) | (indices[-2] + 1)


def _keep_status(mode, data, size, frames, address):
    if mode == "raise":
        raise OSError("native failure")
    indices = _decode(data, size)
    if mode == "blank":
        return len(indices) - 1
    ctypes.memset(address, 1, frames)
    mask = (ctypes.c_ubyte * frames).from_address(address)
    for index in indices[:-1]:
        mask[index] = 0
    if mode == "final":
        mask[indices[-1]] = 0
    elif mode == "shift":
        mask[indices[0]] = 1
        mask[indices[0] + 1] = 0
    return len(indices) - (2 if mode == "status" else 1)


class _Function:
    """Fake native export with ctypes-style signature attributes."""

    def __init__(self, name, arguments, impl, calls):
        self.name, self.impl, self.calls = name, impl, calls
        self.argtypes = arguments
        self.restype = ctypes.c_int64

    def __call__(self, *args):
        self.calls.append((self.name,) + args)
        return self.impl(*args)


def _native(keep="ok", message=_message_status):
    calls, functions = [], {}

    def add(name, arguments, impl):
        functions[name] = _Function(name, list(arguments), impl, calls)

    add(_MESSAGE, _PAIR, message)
    add(_INDICES, _TRIPLE, _indices_status)
    if keep is not None:
        arguments = _TRIPLE if keep == "signature" else _KEEP_ARGS
        add(_KEEP, arguments, lambda *args: _keep_status(keep, *args))
    return calls, functions


def _item(index, phase):
    item = {"type": "agent_message", "text": "m%d" % index, "phase": phase}
    return {"type": "item.completed", "item": item}


def _frames(length, positions):
    assert 2 <= positions[0] and positions[-1] < length - 1
    frames = [{"type": "event", "seq": index} for index in range(length)]
    for index in positions[:-1]:
        frames[index] = _item(index, "commentary")
    frames[positions[-1]] = _item(positions[-1], "final_answer")
    return frames


def _scattered(count, gap):
    return [2 + index * gap for index in range(count)]


class FragmentedRoutingTest(unittest.TestCase):
    def _run(self, frames, functions, helper=phase_filter):
        legacy_calls, sentinel = [], object()

        def legacy(argument):
            legacy_calls.append(argument)
            return sentinel

        native = mock.patch.object(message_phase, "_native", return_value=(ctypes, functions))
        loader = mock.patch.object(message_phase, "_phase_filter", return_value=helper)
        with native:
            with loader:
                result = message_phase.select_messages(frames, legacy)
        return result, legacy_calls, sentinel

    def _assert_kept(self, length, positions, route, keep="ok", helper=phase_filter):
        frames = _frames(length, positions)
        snapshot = list(frames)
        calls, functions = _native(keep)
        result, legacy_calls, _ = self._run(frames, functions, helper)
        dropped = set(positions[:-1])
        expected = [frame for index, frame in enumerate(snapshot) if index not in dropped]
        self.assertEqual(legacy_calls, [])
        self.assertEqual([call[0] for call in calls], [route])
        self.assertIsNot(result, frames)
        self.assertEqual(len(result), len(expected))
        self.assertTrue(all(map(operator.is_, result, expected)))
        self.assertEqual(len(frames), len(snapshot))
        self.assertTrue(all(map(operator.is_, frames, snapshot)))
        return calls

    def test_scattered_chain_uses_keep_in_new_region(self):
        for count in (256, 257):
            for length, gap in ((4 * count + 1, 4), (5 * count, 5)):
                with self.subTest(count=count, length=length):
                    positions = _scattered(count, gap)
                    calls = self._assert_kept(length, positions, _KEEP)
                    packed = array("H", positions).tobytes()
                    self.assertEqual(calls[0][1:4], (packed, len(packed), length))
                    self.assertIsInstance(calls[0][4], int)

    def test_outside_new_region_keeps_message_path(self):
        cases = ((255, 5 * 255, 5), (255, 4 * 255 + 1, 4), (256, 5 * 256 + 1, 5),
                 (257, 5 * 257 + 1, 5), (64, 5 * 64, 5))
        for count, length, gap in cases:
            with self.subTest(count=count, length=length):
                self._assert_kept(length, _scattered(count, gap), _MESSAGE)

    def test_dense_boundary_keeps_existing_keep_route(self):
        for count in (64, 256):
            with self.subTest(count=count):
                self._assert_kept(4 * count, _scattered(count, 4), _KEEP)

    def test_missing_keep_or_helper_uses_message_path(self):
        for count in (256, 257):
            with self.subTest(count=count):
                positions = _scattered(count, 5)
                self._assert_kept(5 * count, positions, _MESSAGE, keep=None)
                self._assert_kept(5 * count, positions, _MESSAGE, helper=None)

    def test_contiguous_chain_uses_indices(self):
        for count, length in ((256, 5 * 256), (256, 5 * 256 + 1), (64, 400)):
            with self.subTest(count=count, length=length):
                positions = list(range(2, count + 1)) + [length - 3]
                self._assert_kept(length, positions, _INDICES)

    def test_invalid_keep_result_uses_legacy_once(self):
        positions = _scattered(256, 5)
        modes = (("final", [_KEEP]), ("shift", [_KEEP]), ("status", [_KEEP]),
                 ("blank", [_KEEP]), ("raise", [_KEEP]), ("signature", []))
        for mode, route in modes:
            with self.subTest(mode=mode):
                frames = _frames(1280, positions)
                snapshot = list(frames)
                calls, functions = _native(mode)
                result, legacy_calls, sentinel = self._run(frames, functions)
                self.assertIs(result, sentinel)
                self.assertEqual(len(legacy_calls), 1)
                self.assertIs(legacy_calls[0], frames)
                self.assertEqual([call[0] for call in calls], route)
                self.assertTrue(all(map(operator.is_, frames, snapshot)))

    def test_invalid_message_without_keep_uses_legacy_once(self):
        frames = _frames(1280, _scattered(256, 5))
        calls, functions = _native(None, message=lambda tags, length: -2)
        result, legacy_calls, sentinel = self._run(frames, functions)
        self.assertIs(result, sentinel)
        self.assertEqual(len(legacy_calls), 1)
        self.assertIs(legacy_calls[0], frames)
        self.assertEqual([call[0] for call in calls], [_MESSAGE])

    def test_helper_declines_non_uint16_indices(self):
        positions = _scattered(256, 5)
        frames = _frames(1280, positions)
        calls, functions = _native()
        sentinel = object()
        candidates = [array(code, positions) for code in ("I", "L", "Q")]
        candidates.append(list(positions))
        for indices in candidates:
            result = phase_filter.select(frames, indices, functions, ctypes,
                                         message_phase._copy_span, sentinel)
            self.assertIs(result, NotImplemented)
        self.assertEqual(calls, [])

    def test_flat_modules_are_isolated(self):
        self.assertFalse(message_phase.__package__)
        self.assertFalse(phase_filter.__package__)
        self.assertEqual(Path(message_phase.__file__).resolve().parent, _USAGE)
        self.assertEqual(Path(phase_filter.__file__).resolve().parent, _USAGE)


if __name__ == "__main__":
    unittest.main()
