import ctypes
import types
import unittest
from unittest import mock

import message_phase
import native_metrics

OLD = message_phase._EXPORT
MASK = message_phase._MASK_EXPORT
SIG = [ctypes.c_char_p, ctypes.c_int64]
LEGACY = object()


class Fake:
    def __init__(self, result, argtypes=SIG, restype=ctypes.c_int64):
        self.result, self.calls = result, []
        self.argtypes, self.restype = list(argtypes), restype

    def __call__(self, data, size):
        self.calls.append((data, size))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def msg(phase, text="t"):
    return {"type": "item.completed",
            "item": {"type": "agent_message", "phase": phase, "text": text}}


def other(n):
    return {"type": "turn.started", "n": n}


def chain():
    # Physical gaps and sparse nonmessages: string, non-agent item, plain dicts.
    return [other(0), other(1), msg("commentary"), "noise",
            {"item": {"type": "reasoning"}}, msg("commentary"),
            msg("final_answer")] + [other(i) for i in range(7, 32)]


def sized(n, count=3):
    frames = [other(i) for i in range(n)]
    for index in [2] + list(range(n - count, n - 2)):
        frames[index] = msg("commentary")
    frames[n - 2] = msg("final_answer")
    return frames


class PhaseMaskTest(unittest.TestCase):
    def setUp(self):
        self.functions = {}
        self.legacy_calls = []
        for name, value in (("_ctypes", ctypes),
                            ("_load", lambda: self.functions)):
            patcher = mock.patch.object(native_metrics, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def legacy(self, frames):
        self.legacy_calls.append(frames)
        return LEGACY

    def run_select(self, frames):
        return message_phase.select_messages(frames, self.legacy)

    def install(self, old=None, mask=None):
        self.old = old if old is not None else Fake(3)
        self.functions[OLD] = self.old
        if mask is not None:
            self.functions[MASK] = mask
        return mask

    def assert_kept(self, result, frames, kept):
        self.assertIsNot(result, frames)
        self.assertEqual(len(result), len(kept))
        for got, index in zip(result, kept):
            self.assertIs(got, frames[index])

    def test_bind_independent(self):
        class Broken:
            def __setattr__(self, name, value):
                raise TypeError(name)

        old = types.SimpleNamespace()
        lib = types.SimpleNamespace(ccc_message_phase=old,
                                    ccc_phase_drop_mask=Broken())
        functions = {}
        message_phase.bind(lib, functions, ctypes)
        self.assertEqual(list(functions), [OLD])
        self.assertEqual(old.argtypes, SIG)
        self.assertIs(old.restype, ctypes.c_int64)
        mask = types.SimpleNamespace()
        lib = types.SimpleNamespace(ccc_message_phase=old,
                                    ccc_phase_drop_mask=mask)
        functions = {}
        message_phase.bind(lib, functions, ctypes)
        self.assertEqual(functions, {OLD: old, MASK: mask})
        self.assertEqual(mask.argtypes, SIG)
        self.assertIs(mask.restype, ctypes.c_int64)
        functions = {}
        message_phase.bind(types.SimpleNamespace(ccc_message_phase=old),
                           functions, ctypes)
        self.assertEqual(list(functions), [OLD])

    def test_mask_success(self):
        frames = chain()
        mask = self.install(mask=Fake((1 << 2) | (1 << 5)))
        result = self.run_select(frames)
        packed = bytes([4, 4, 1, 4, 4, 1, 2] + [4] * 25)
        self.assertEqual(mask.calls, [(packed, 32)])
        self.assertEqual(self.old.calls, [])
        self.assertEqual(self.legacy_calls, [])
        self.assert_kept(result, frames, [0, 1, 3, 4] + list(range(6, 32)))

    def test_absent_mask_uses_old_abi(self):
        frames = chain()
        self.install()
        result = self.run_select(frames)
        self.assertEqual(self.old.calls, [(bytes([1, 1, 2]), 3)])
        self.assertEqual(self.legacy_calls, [])
        self.assert_kept(result, frames, [0, 1, 3, 4] + list(range(6, 32)))

    def test_size_and_count_boundaries(self):
        for size in (31, 32, 63, 64):
            for count in (2, 3, 4):
                with self.subTest(size=size, count=count):
                    frames = sized(size, count)
                    dropped = [2] + list(range(size - count, size - 2))
                    bits = sum(1 << index for index in dropped)
                    mask = self.install(old=Fake(count), mask=Fake(bits))
                    result = self.run_select(frames)
                    if 32 <= size <= 63 and count <= 3:
                        physical = bytearray([4]) * size
                        for index in dropped:
                            physical[index] = 1
                        physical[size - 2] = 2
                        self.assertEqual(mask.calls, [(bytes(physical), size)])
                        self.assertEqual(self.old.calls, [])
                    else:
                        self.assertEqual(mask.calls, [])
                        packed = bytes([1] * (count - 1) + [2])
                        self.assertEqual(self.old.calls, [(packed, count)])
                    kept = [i for i in range(size) if i not in dropped]
                    self.assert_kept(result, frames, kept)
                    self.assertEqual(self.legacy_calls, [])

    def test_wrong_mask_results_use_legacy_once(self):
        bad = [True, False, 0, -1, -2, 1 << 2, (1 << 2) | (1 << 5) | 1,
               20.0, None, RuntimeError("boom")]
        for status in bad:
            with self.subTest(status=status):
                self.legacy_calls = []
                frames = chain()
                mask = self.install(mask=Fake(status))
                self.assertIs(self.run_select(frames), LEGACY)
                self.assertEqual(len(mask.calls), 1)
                self.assertEqual(self.old.calls, [])
                self.assertEqual(self.legacy_calls, [frames])

    def test_wrong_mask_signature_uses_legacy(self):
        for args, res in (([ctypes.c_char_p, ctypes.c_int32], ctypes.c_int64),
                          (SIG, ctypes.c_int32)):
            with self.subTest(args=args, res=res):
                self.legacy_calls = []
                mask = self.install(mask=Fake(36, args, res))
                self.assertIs(self.run_select(chain()), LEGACY)
                self.assertEqual((mask.calls, self.old.calls), ([], []))
                self.assertEqual(len(self.legacy_calls), 1)

    def test_legacy_error_propagates_once(self):
        self.install(mask=Fake(RuntimeError("native")))
        calls = []

        def legacy(frames):
            calls.append(frames)
            raise ValueError("legacy")

        with self.assertRaises(ValueError):
            message_phase.select_messages(chain(), legacy)
        self.assertEqual(len(calls), 1)

    def test_single_old_only(self):
        for size in (4, 32, 63, 64):
            for tag, phase, status in ((0, None, 0), (1, "commentary", -2),
                                       (2, "final_answer", 1), (3, "x", -2)):
                with self.subTest(size=size, tag=tag):
                    frames = [other(i) for i in range(size)]
                    frames[2] = msg(phase)
                    if tag == 0:
                        del frames[2]["item"]["phase"]
                    mask = self.install(old=Fake(status), mask=Fake(4))
                    result = self.run_select(frames)
                    self.assertEqual(mask.calls, [])
                    self.assertEqual(self.old.calls, [(bytes([tag]), 1)])
                    if status == 1:
                        self.assert_kept(result, frames, range(size))
                    elif status == 0:
                        self.assertIs(result, frames)
                    else:
                        self.assertIsNone(result)
                    self.assertEqual(self.legacy_calls, [])

    def test_invalid_chain_stays_on_old_abi(self):
        frames = [other(0), other(1), msg("commentary"), msg("x")]
        frames += [other(i) for i in range(4, 32)]
        mask = self.install(old=Fake(-2), mask=Fake(4))
        self.assertIsNone(self.run_select(frames))
        self.assertEqual(mask.calls, [])
        self.assertEqual(self.old.calls, [(bytes([1, 3]), 2)])
        self.assertEqual(self.legacy_calls, [])

    def test_old_abi_bool_status_rejected(self):
        frames = [other(i) for i in range(32)]
        frames[2] = msg("final_answer")
        mask = self.install(old=Fake(True), mask=Fake(4))
        self.assertIs(self.run_select(frames), LEGACY)
        self.assertEqual(mask.calls, [])
        self.assertEqual(self.old.calls, [(bytes([2]), 1)])
        self.assertEqual(self.legacy_calls, [frames])

    def test_message_cap_uses_legacy(self):
        frames = [{"item": {"type": "agent_message"}}] * 8193
        mask = self.install(mask=Fake(0))
        self.assertIs(self.run_select(frames), LEGACY)
        self.assertEqual((mask.calls, self.old.calls), ([], []))
        self.assertEqual(len(self.legacy_calls), 1)


if __name__ == "__main__":
    unittest.main()
