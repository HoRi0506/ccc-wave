"""Behavior checks for optional index and keep-mask filtering."""

from array import array
import ctypes
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3] / "wave" / "usage"


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


phase_filter = load("_phase_filter_tests", "phase_filter.py")
message_phase = load("_message_phase_tests", "message_phase.py")
INDEX, KEEP = phase_filter._INDICES_EXPORT, phase_filter._KEEP_EXPORT


class Function:
    def __init__(self, callback, arity):
        self.callback, self.calls = callback, []
        self.argtypes = [ctypes.c_char_p] + [ctypes.c_int64] * (arity - 1)
        if arity == 4:
            self.argtypes[-1] = ctypes.c_void_p
        self.restype = ctypes.c_int64

    def __call__(self, *args):
        self.calls.append(args)
        return self.callback(*args)


class PhaseFilterTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(sys.modules, {"phase_filter": phase_filter})
        patch.start()
        self.addCleanup(patch.stop)

    def frames(self, fragmented=False, gap=False, count=64):
        frames = [{"type": "start"}, {"type": "metadata"}]
        for index in range(count):
            if (fragmented and index == 20) or (gap and index == count - 1):
                frames.append({"type": "tool", "identity": object()})
            phase = "final_answer" if index == count - 1 else "commentary"
            frames.append({"type": "item.completed", "item": {
                "type": "agent_message", "text": str(index), "phase": phase}})
        frames.append({"type": "end"})
        return frames

    def indices(self, frames):
        return array("H", (i for i, f in enumerate(frames) if "item" in f))

    def expected(self, frames):
        return [f for f in frames
                if f.get("item", {}).get("phase") != "commentary"]

    def encoded(self, frames):
        indices = self.indices(frames)
        return (indices[0] << 32) | (indices[-2] + 1)

    def native(self, frames, fragmented=False, corruption=None):
        indices = self.indices(frames)

        def callback(data, size, total, *output):
            self.assertEqual(data, indices.tobytes())
            self.assertEqual(size, len(indices) * 2)
            self.assertEqual(total, len(frames))
            if not fragmented:
                self.assertEqual(output, ())
                return self.encoded(frames)
            self.assertIs(type(output[0]), int)
            buf = (ctypes.c_ubyte * total).from_address(output[0])
            buf[:] = bytes([1]) * total
            for index in indices[:-1]:
                buf[index] = 0
            if corruption in ("one", "swap"):
                buf[indices[0]] = 1
            if corruption in ("zero", "swap"):
                buf[0] = 0
            if corruption == "other":
                buf[0] = 2
            return len(indices) - 1

        return Function(callback, 4 if fragmented else 3)

    def run_filter(self, frames, functions):
        legacy = mock.Mock(return_value=object())
        with mock.patch.object(message_phase, "_native",
                               return_value=(ctypes, functions)):
            result = message_phase.select_messages(frames, legacy)
        return result, legacy

    def assert_retained(self, frames, result):
        self.assertIs(type(result), list)
        self.assertIsNot(result, frames)
        self.assertEqual(list(map(id, result)), list(map(id, self.expected(frames))))

    def test_bind_independent_exports(self):
        for names in ((), (INDEX,), (KEEP,), (INDEX, KEEP)):
            with self.subTest(names=names):
                library = SimpleNamespace(**{
                    name: Function(lambda *args: 0, 2) for name in names})
                functions = {}
                message_phase.bind(library, functions, ctypes)
                self.assertEqual(set(functions), set(names))
                for name, function in functions.items():
                    args = [ctypes.c_char_p, ctypes.c_int64, ctypes.c_int64]
                    if name == KEEP:
                        args.append(ctypes.c_void_p)
                    self.assertEqual(function.argtypes, args)
                    self.assertIs(function.restype, ctypes.c_int64)

        class Broken:
            def __setattr__(self, name, value):
                raise RuntimeError("binding failed")

        for bad, good in ((INDEX, KEEP), (KEEP, INDEX)):
            functions = {bad: object()}
            library = SimpleNamespace(**{bad: Broken(), good: Function(int, 2)})
            phase_filter.bind(library, functions, ctypes)
            self.assertEqual(set(functions), {good})

    def test_isolated_exports_preserve_identity_and_final_gap(self):
        for fragmented in (False, True):
            for gap in (False, True):
                with self.subTest(fragmented=fragmented, gap=gap):
                    frames = self.frames(fragmented, gap)
                    function = self.native(frames, fragmented)
                    name = KEEP if fragmented else INDEX
                    with mock.patch.object(message_phase, "_copy_span",
                                           wraps=message_phase._copy_span) as copy:
                        result, legacy = self.run_filter(frames, {name: function})
                    self.assert_retained(frames, result)
                    legacy.assert_not_called()
                    self.assertEqual(len(function.calls), 1)
                    self.assertEqual(copy.call_count, 0 if fragmented else 2)

    def test_bad_exports_use_legacy_once_without_another_native_call(self):
        class IntSubclass(int):
            pass

        def fail(*args):
            raise RuntimeError("native failure")

        for fragmented in (False, True):
            for fault in ("value", "bool", "subclass", "exception", "args", "restype"):
                with self.subTest(fragmented=fragmented, fault=fault):
                    frames = self.frames(fragmented)
                    function = self.native(frames, fragmented)
                    expected = 63 if fragmented else self.encoded(frames)
                    if fault in ("value", "bool", "subclass"):
                        value = {"value": -1, "bool": True,
                                 "subclass": IntSubclass(expected)}[fault]
                        function.callback = lambda *args: value
                    elif fault == "exception":
                        function.callback = fail
                    elif fault == "args":
                        function.argtypes = function.argtypes[:-1]
                    else:
                        function.restype = ctypes.c_uint64
                    old_span, old_status = Function(int, 2), Function(int, 2)
                    functions = {KEEP if fragmented else INDEX: function,
                                 message_phase._SPAN_EXPORT: old_span,
                                 message_phase._EXPORT: old_status}
                    result, legacy = self.run_filter(frames, functions)
                    self.assertIs(result, legacy.return_value)
                    legacy.assert_called_once_with(frames)
                    self.assertEqual(old_span.calls, [])
                    self.assertEqual(old_status.calls, [])
                    self.assertEqual(len(function.calls),
                                     0 if fault in ("args", "restype") else 1)

    def test_corrupt_masks_use_legacy_once(self):
        for corruption in ("zero", "one", "swap", "other"):
            with self.subTest(corruption=corruption):
                frames = self.frames(fragmented=True)
                function = self.native(frames, True, corruption)
                old_span = Function(int, 2)
                result, legacy = self.run_filter(frames, {
                    KEEP: function, message_phase._SPAN_EXPORT: old_span})
                self.assertIs(result, legacy.return_value)
                legacy.assert_called_once_with(frames)
                self.assertEqual(len(function.calls), 1)
                self.assertEqual(old_span.calls, [])

    def test_missing_applicable_export_uses_existing_paths(self):
        for fragmented in (False, True):
            for with_span in (False, True):
                frames = self.frames(fragmented)
                unused = Function(int, 3 if fragmented else 4)
                status = Function(lambda *args: 64, 2)
                functions = {INDEX if fragmented else KEEP: unused,
                             message_phase._EXPORT: status}
                span = Function(lambda *args: 0 if fragmented else self.encoded(frames), 2)
                if with_span:
                    functions[message_phase._SPAN_EXPORT] = span
                result, legacy = self.run_filter(frames, functions)
                self.assert_retained(frames, result)
                legacy.assert_not_called()
                self.assertEqual(unused.calls, [])
                self.assertEqual(len(span.calls), int(with_span))
                self.assertEqual(len(status.calls), int(not with_span))

    def test_unsupported_arrays_defer_to_existing_paths(self):
        class ArraySubclass(array):
            pass

        frames = self.frames()
        for indices in ([], array("I", [2, 3]), ArraySubclass("H", [2, 3])):
            result = phase_filter.select(frames, indices, {}, ctypes,
                                         message_phase._copy_span, object())
            self.assertIs(result, NotImplemented)

    def test_flat_missing_helper_preserves_binding_and_selection(self):
        frames = self.frames(gap=True)
        status = Function(lambda *args: 64, 2)
        library = SimpleNamespace(**{message_phase._EXPORT: status})
        with mock.patch.dict(sys.modules, {"phase_filter": None}):
            functions = {}
            message_phase.bind(library, functions, ctypes)
            result, legacy = self.run_filter(frames, functions)
        self.assert_retained(frames, result)
        legacy.assert_not_called()
        self.assertEqual(len(status.calls), 1)

    def test_package_import(self):
        package = ModuleType("_phase_filter_test_package")
        package.__path__ = [str(ROOT)]
        with mock.patch.dict(sys.modules, {
                package.__name__: package,
                package.__name__ + ".phase_filter": phase_filter}):
            module = load(package.__name__ + ".message_phase", "message_phase.py")
            self.assertIs(module._phase_filter(), phase_filter)
