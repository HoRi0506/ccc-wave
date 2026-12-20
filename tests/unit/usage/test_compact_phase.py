"""Exercise compact phase routing through flat imports and fake native exports."""

from array import array
import ctypes
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "wave" / "usage"))
try:
    import message_phase
    import phase_filter
finally:
    sys.path.pop(0)

_EXPORTS = {
    "message": "ccc_message_phase",
    "indices": "ccc_phase_indices",
    "keep": "ccc_phase_keep",
    "span": "ccc_phase_span",
    "mask": "ccc_phase_drop_mask",
}


def _frames(count, length=None, gap=0, fragmented=False):
    step = 2 if fragmented else 1
    indices = [2 + step * index for index in range(count)]
    if indices:
        indices[-1] += gap
    if length is None:
        length = indices[-1] + 2 if indices else 0
    frames = [{"type": "event"} for _ in range(length)]
    for number, index in enumerate(indices):
        frames[index] = {
            "type": "item.completed",
            "item": {"type": "agent_message", "text": str(number),
                     "phase": "final_answer" if number == count - 1 else "commentary"},
        }
    return frames, indices


class CompactPhaseTests(unittest.TestCase):
    def check(self, frames, indices, calls, available=None, fault=None,
              helper=True, outcome="selected"):
        observed = []
        original = tuple(frames)
        fault_name = "indices" if len(indices) >= 64 else "message"

        def export(name):
            def invoke(data, size, *extra):
                observed.append(name)
                self.assertEqual(size, len(data))
                if fault == "exception" and name == fault_name:
                    raise RuntimeError("native failure")
                if name == "message":
                    valid = data == b"\x01" * (len(data) - 1) + b"\x02"
                    status = 0 if not any(data) else len(data) if valid else -2
                elif name == "mask":
                    status = sum(1 << i for i, tag in enumerate(data) if tag == 1)
                elif name == "span":
                    dropped = [i for i, tag in enumerate(data) if tag == 1]
                    contiguous = dropped[-1] - dropped[0] == len(dropped) - 1
                    status = (dropped[0] << 32) | (dropped[-1] + 1) if contiguous else 0
                else:
                    packed = array("H")
                    packed.frombytes(data)
                    self.assertEqual(list(packed), indices)
                    self.assertEqual(extra[0], len(frames))
                    if name == "indices":
                        status = (packed[0] << 32) | (packed[-2] + 1)
                    else:
                        buf = (ctypes.c_ubyte * extra[0]).from_address(extra[1])
                        buf[:] = [1] * len(buf)
                        for index in packed[:-1]:
                            buf[index] = 0
                        status = len(packed) - 1
                if name == fault_name and fault == "mismatch":
                    return -1
                if name == fault_name and fault == "bool":
                    return True
                return status

            invoke.argtypes = [ctypes.c_char_p, ctypes.c_int64]
            if name in ("indices", "keep"):
                invoke.argtypes.append(ctypes.c_int64)
            if name == "keep":
                invoke.argtypes.append(ctypes.c_void_p)
            invoke.restype = ctypes.c_int64
            if name == fault_name and fault == "signature":
                invoke.argtypes = []
            if name == fault_name and fault == "restype":
                invoke.restype = ctypes.c_int32
            return invoke

        names = _EXPORTS if available is None else available
        functions = {_EXPORTS[name]: export(name) for name in names}
        legacy = Mock(return_value=object())
        with patch.object(message_phase, "_native", return_value=(ctypes, functions)) as load:
            with patch.object(message_phase, "_phase_filter",
                              return_value=phase_filter if helper else None) as lookup:
                result = message_phase.select_messages(frames, legacy)
        self.assertEqual(tuple(map(id, frames)), tuple(map(id, original)))
        if len(indices) < 64:
            lookup.assert_not_called()
        self.assertEqual(observed, calls)
        if outcome == "fallback":
            self.assertIs(result, legacy.return_value)
            legacy.assert_called_once_with(frames)
        else:
            legacy.assert_not_called()
            if outcome == "invalid":
                self.assertIsNone(result)
            elif outcome == "same":
                self.assertIs(result, frames)
            else:
                dropped = set(indices[:-1])
                expected = [frame for i, frame in enumerate(frames) if i not in dropped]
                self.assertIs(type(result), list)
                self.assertIsNot(result, frames)
                self.assertEqual(len(result), len(expected))
                self.assertTrue(all(a is b for a, b in zip(result, expected)))
        return load

    def test_message_count_and_density_boundaries(self):
        for count, length, route in ((3, 16, "message"), (3, 32, "mask"),
                                     (3, 63, "mask"), (3, 64, "message"),
                                     (4, 32, "message"), (63, 256, "message"),
                                     (64, 256, "indices"), (64, 257, "indices")):
            with self.subTest(count=count, length=length):
                self.check(*_frames(count, length), [route])

    def test_sparse_maximum_and_overflow(self):
        self.check(*_frames(8192, 40000), ["indices"])
        load = self.check(*_frames(8193, 40000), [], outcome="fallback")
        load.assert_not_called()

    def test_frame_count_boundaries(self):
        for count in (4, 63, 64):
            for length in (65536, 65537):
                with self.subTest(count=count, length=length):
                    route = "indices" if count >= 64 and length == 65536 else "message"
                    self.check(*_frames(count, length), [route])

    def test_gap_before_final_does_not_fragment_commentary(self):
        for count in (4, 63, 64):
            with self.subTest(count=count):
                route = "indices" if count >= 64 else "message"
                self.check(*_frames(count, 512, gap=100), [route])

    def test_fragmented_chains_preserve_old_gate(self):
        for count, length, route in ((4, 32, "message"), (63, 512, "message"),
                                     (64, 257, "message"), (64, 256, "keep")):
            with self.subTest(count=count, length=length):
                self.check(*_frames(count, length, fragmented=True), [route])

    def test_missing_indices_preserves_message_route_without_conversion(self):
        available = tuple(name for name in _EXPORTS if name != "indices")
        with patch.object(phase_filter, "array", side_effect=AssertionError("conversion")):
            for count, length in ((4, 128), (63, 512), (64, 512), (8192, 40000)):
                with self.subTest(count=count):
                    self.check(*_frames(count, length), ["message"], available=available)
        self.check(*_frames(64, 256), ["span"], available=available)

    def test_missing_helper_preserves_previous_routes(self):
        for count, length in ((4, 128), (63, 512), (64, 512)):
            with self.subTest(count=count):
                self.check(*_frames(count, length), ["message"], helper=False)
        self.check(*_frames(64, 256), ["span"], helper=False)

    def test_invalid_indices_export_uses_legacy_once(self):
        for count, length in ((64, 256), (64, 512)):
            for fault in ("signature", "restype", "mismatch", "bool", "exception"):
                with self.subTest(count=count, length=length, fault=fault):
                    calls = [] if fault in ("signature", "restype") else ["indices"]
                    self.check(*_frames(count, length), calls, fault=fault,
                               outcome="fallback")

    def test_short_chains_never_convert_indices(self):
        with patch.object(message_phase, "array", side_effect=AssertionError("conversion")):
            with patch.object(phase_filter, "array", side_effect=AssertionError("conversion")):
                for count in (4, 63):
                    for length in (512, 65536, 65537):
                        with self.subTest(count=count, length=length):
                            self.check(*_frames(count, length), ["message"])

    def test_short_missing_or_faulty_message_uses_legacy_once(self):
        available = tuple(name for name in _EXPORTS if name != "message")
        for count in (4, 63):
            with self.subTest(count=count, fault="missing"):
                self.check(*_frames(count, 512), [], available=available,
                           outcome="fallback")
            for fault in ("signature", "restype", "mismatch", "bool", "exception"):
                with self.subTest(count=count, fault=fault):
                    calls = [] if fault in ("signature", "restype") else ["message"]
                    self.check(*_frames(count, 512), calls, fault=fault,
                               outcome="fallback")

    def test_short_contiguous_large_spans_use_chunked_copy(self):
        for count in (4, 63):
            frames, indices = _frames(count, 4096, gap=1024)
            frames = [{"type": "event"} for _ in range(2048)] + frames
            indices = [index + 2048 for index in indices]
            with patch.object(message_phase, "_retain", side_effect=AssertionError("drops")):
                with patch.object(message_phase, "_copy_span",
                                  wraps=message_phase._copy_span) as copy_span:
                    self.check(frames, indices, ["message"])
            self.assertEqual([call.args[2:] for call in copy_span.call_args_list],
                             [(0, indices[0]), (indices[-2] + 1, None)])

    def test_sparse_unsupported_array_keeps_message_route(self):
        def unsupported(code, values):
            self.assertEqual(code, "H")
            return array("I", values)

        with patch.object(message_phase, "array", side_effect=unsupported):
            self.check(*_frames(64, 512), ["message"])

    def test_existing_selector_still_rejects_lists_and_array_subclasses(self):
        class DerivedArray(array):
            pass

        function = Mock(side_effect=AssertionError("native invocation"))
        functions = {"ccc_phase_indices": function}
        for indices in ([2, 3, 4, 5], DerivedArray("H", [2, 3, 4, 5]),
                        array("I", [2, 3, 4, 5])):
            with self.subTest(kind=type(indices), code=getattr(indices, "typecode", None)):
                result = phase_filter.select([None] * 8, indices, functions, ctypes,
                                             message_phase._copy_span, object())
                self.assertIs(result, NotImplemented)
        function.assert_not_called()

    def test_empty_unphased_and_malformed_inputs_do_not_use_new_routes(self):
        load = self.check(*_frames(0), [], outcome="same")
        load.assert_not_called()
        for count in (4, 64):
            frames, indices = _frames(count, 512)
            for index in indices:
                del frames[index]["item"]["phase"]
            self.check(frames, indices, ["message"], outcome="same")
            for phase in ("unknown", None):
                frames, indices = _frames(count, 512)
                frames[indices[0]]["item"]["phase"] = phase
                self.check(frames, indices, ["message"], outcome="invalid")
