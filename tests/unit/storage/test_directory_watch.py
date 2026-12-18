from contextlib import contextmanager, ExitStack
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import linux_events as events
import native_metrics as metrics


@contextmanager
def backend(native=None):
    libc, poller, close = Mock(), Mock(), Mock()
    libc.inotify_init1.return_value = 20
    libc.inotify_add_watch.return_value = 7
    poller.poll.return_value = []
    factory, saved_errno = Mock(return_value=libc), Mock(return_value=1)
    with ExitStack() as stack:
        for replacement in (
            patch.object(events, "_directory_backend", return_value=native),
            patch.object(events.ctypes, "CDLL", factory),
            patch.object(events.ctypes, "get_errno", saved_errno),
            patch.object(events.select, "poll", return_value=poller),
            patch.object(events.os, "close", close),
        ):
            stack.enter_context(replacement)
        yield SimpleNamespace(libc=libc, poller=poller, close=close,
                              factory=factory, errno=saved_errno)


class DirectoryWatchTests(unittest.TestCase):
    def assert_oserror(self, actual, code):
        expected = OSError(code, os.strerror(code))
        for attribute in ("errno", "strerror", "filename", "args"):
            self.assertEqual(getattr(actual, attribute), getattr(expected, attribute))

    def test_native_init_add_fsencode_and_cleanup(self):
        native = Mock(side_effect=[21, 7, 8])
        paths = ["folder", b"raw-\xff"]
        with backend(native) as state:
            with events.watch(paths):
                state.close.assert_not_called()
            expected = [call(b"", 0, -1)]
            expected += [call(os.fsencode(p), len(os.fsencode(p)), 21) for p in paths]
            self.assertEqual(native.call_args_list, expected)
            state.factory.assert_called_once_with(None, use_errno=True)
            state.libc.inotify_init1.assert_not_called()
            state.libc.inotify_add_watch.assert_not_called()
            state.poller.register.assert_called_once_with(21, events.select.POLLIN)
            state.close.assert_called_once_with(21)

    def test_legacy_init_always_uses_legacy_add(self):
        for native in (None, Mock(return_value=-1)):
            with self.subTest(native=native), backend(native) as state:
                with events.watch([b"first", "second"]):
                    pass
                state.libc.inotify_init1.assert_called_once_with(os.O_CLOEXEC | os.O_NONBLOCK)
                self.assertEqual(state.libc.inotify_add_watch.call_args_list, [
                    call(20, b"first", 0x03000000 | 0x0fce),
                    call(20, b"second", 0x03000000 | 0x0fce),
                ])
                state.close.assert_called_once_with(20)
                if native is not None:
                    native.assert_called_once_with(b"", 0, -1)

    def test_invalid_or_unsupported_add_falls_back_per_path(self):
        paths = [b"", b"a\0b", b"x" * 4097, b"valid"]
        native = Mock(side_effect=[21, -1, -1, -1, 8])
        with backend(native) as state:
            with events.watch(paths):
                pass
            self.assertEqual(native.call_args_list, [call(b"", 0, -1)] + [
                call(path, len(path), 21) for path in paths
            ])
            self.assertEqual(state.libc.inotify_add_watch.call_args_list, [
                call(21, path, 0x03000000 | 0x0fce) for path in paths[:-1]
            ])
            state.libc.inotify_init1.assert_not_called()
            state.close.assert_called_once_with(21)

    def test_errors_match_legacy_and_never_retry(self):
        for use_native in (False, True):
            for stage in ("init", "add"):
                for code in (1, 5):
                    failure = -(code + 1)
                    results = [failure] if stage == "init" else [21, failure]
                    native = Mock(side_effect=results) if use_native else None
                    with self.subTest(native=use_native, stage=stage, errno=code):
                        with backend(native) as state:
                            state.errno.return_value = code
                            if not use_native:
                                function = (state.libc.inotify_init1 if stage == "init"
                                            else state.libc.inotify_add_watch)
                                function.return_value = -1
                            with self.assertRaises(OSError) as caught:
                                with events.watch([b"path"]):
                                    pass
                            self.assert_oserror(caught.exception, code)
                            fd = 21 if use_native else 20
                            expected = [call(fd)] if stage == "add" else []
                            self.assertEqual(state.close.call_args_list, expected)
                            state.poller.register.assert_not_called()
                            if use_native:
                                self.assertEqual(native.call_count, len(results))
                                state.libc.inotify_init1.assert_not_called()
                                state.libc.inotify_add_watch.assert_not_called()
                                state.errno.assert_not_called()
                            else:
                                self.assertEqual(state.libc.inotify_init1.call_count, 1)
                                self.assertEqual(state.libc.inotify_add_watch.call_count,
                                                 int(stage == "add"))

    def test_encoding_error_closes_acquired_descriptor(self):
        for native in (None, Mock(return_value=21)):
            with self.subTest(native=native), backend(native) as state:
                with self.assertRaises(TypeError):
                    with events.watch([object()]):
                        pass
                state.close.assert_called_once_with(20 if native is None else 21)
                state.libc.inotify_add_watch.assert_not_called()
                if native is not None:
                    native.assert_called_once_with(b"", 0, -1)

    def test_legacy_library_load_error_precedes_native_and_has_no_fd(self):
        native = Mock()
        with backend(native) as state:
            state.factory.side_effect = OSError(2, os.strerror(2))
            with self.assertRaises(OSError) as caught:
                with events.watch([b"path"]):
                    pass
            self.assert_oserror(caught.exception, 2)
            native.assert_not_called()
            state.close.assert_not_called()

    def test_later_legacy_path_error_closes_native_descriptor(self):
        native = Mock(side_effect=[21, 7, -1])
        with backend(native) as state:
            state.errno.return_value = 2
            state.libc.inotify_add_watch.return_value = -1
            with self.assertRaises(OSError) as caught:
                with events.watch([b"valid", b"missing"]):
                    pass
            self.assert_oserror(caught.exception, 2)
            self.assertEqual(native.call_count, 3)
            state.libc.inotify_add_watch.assert_called_once_with(
                21, b"missing", 0x03000000 | 0x0fce)
            state.close.assert_called_once_with(21)

    def test_interruption_after_init_closes_descriptor(self):
        native = Mock(side_effect=[21, KeyboardInterrupt])
        with backend(native) as state:
            with self.assertRaises(KeyboardInterrupt):
                with events.watch([b"path"]):
                    pass
            state.close.assert_called_once_with(21)
            state.libc.inotify_add_watch.assert_not_called()

    def test_directory_owner_and_process_events_keep_python_ownership(self):
        def register(stack, pid, native):
            self.assertEqual((pid, native), (42, False))
            stack.callback(events.os.close, 30)
            return 30
        with backend(Mock(side_effect=[21, 7])) as state:
            with patch.object(events, "_register_pid", side_effect=register), \
                    patch.object(events, "_native_events") as native_events, \
                    patch.object(events, "classify", return_value=(False, [42])) as classify:
                with events.watch([b"path"], owner=77, pids=[42]) as wait:
                    self.assertEqual(wait(), [42])
                native_events.assert_not_called()
                self.assertEqual(classify.call_args.args[:3], ([], 21, 77))
            self.assertEqual(state.poller.register.call_args_list, [
                call(21, events.select.POLLIN), call(77, events.select.POLLIN),
                call(30, events.select.POLLIN),
            ])
            state.poller.unregister.assert_called_once_with(30)
            self.assertEqual(state.close.call_args_list, [call(30), call(21)])

    def test_backend_selects_optional_export_and_accepts_older_library(self):
        native = Mock()
        with patch.object(events.sys, "platform", "linux"):
            for functions, expected in (({"ccc_inotify_watch": native}, native),
                                        ({"ccc_inotify_removed": Mock()}, None),
                                        (None, None)):
                with patch.object(metrics, "_load", return_value=functions):
                    self.assertIs(events._directory_backend(), expected)
        native.assert_not_called()

    def test_backend_rejects_non_linux_or_modified_cdll(self):
        with patch.object(metrics, "_load") as load:
            with patch.object(events.sys, "platform", "darwin"):
                self.assertIsNone(events._directory_backend())
            with patch.object(events.sys, "platform", "linux"):
                with patch.object(events.ctypes, "CDLL", Mock()):
                    self.assertIsNone(events._directory_backend())
                with patch.object(events.ctypes.cdll, "_dlltype", Mock()):
                    self.assertIsNone(events._directory_backend())
            load.assert_not_called()

    def test_older_library_binds_without_new_optional_export(self):
        names = (*metrics._SCALAR_ARITY, metrics._SUM, "ccc_inotify_removed")
        library = SimpleNamespace(**{name: Mock() for name in names})
        functions = metrics._bind(library)
        self.assertNotIn("ccc_inotify_watch", functions)
        removed = functions["ccc_inotify_removed"]
        self.assertEqual(removed.argtypes, [metrics._ctypes.c_char_p, metrics._ctypes.c_int64])
        self.assertIs(removed.restype, metrics._ctypes.c_int64)

    def test_pointer_bindings_and_scalar_dispatch_remain_separate(self):
        removed, watch = Mock(), Mock()
        library = SimpleNamespace(ccc_inotify_removed=removed, ccc_inotify_watch=watch)
        functions = {}
        metrics._bind_inotify(library, functions)
        for name, function, arity in (("ccc_inotify_removed", removed, 2),
                                      ("ccc_inotify_watch", watch, 3)):
            self.assertIs(functions[name], function)
            self.assertEqual(function.argtypes,
                             [metrics._ctypes.c_char_p] + [metrics._ctypes.c_int64] * (arity - 1))
            self.assertIs(function.restype, metrics._ctypes.c_int64)
            with patch.object(metrics, "_load") as load:
                self.assertIsNone(metrics.call(name, b"path", 4, 21))
                load.assert_not_called()
        empty = {}
        metrics._bind_inotify(SimpleNamespace(), empty)
        self.assertEqual(empty, {})
