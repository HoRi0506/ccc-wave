import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"wave"))

import asyncio
import contextvars
import json
import threading

import answer_format


class StringSubclass(str):
    pass


class TruthyObject:
    def __bool__(self):
        raise AssertionError("Settings must not be coerced to bool")


class SyntheticDecoder:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def __call__(self, text):
        self.calls.append(text)
        if self.error is not None:
            raise self.error
        return self.result


class AnswerFormatTests(unittest.TestCase):
    def make_error(self):
        return json.JSONDecodeError("Invalid answer", "private answer data", 0)

    def assert_propagates(self, decoder, text):
        with self.assertRaises(type(decoder.error)) as raised:
            answer_format.decode_answer(decoder, text)
        self.assertIs(raised.exception, decoder.error)
        self.assertEqual(len(decoder.calls), 1)
        self.assertIs(decoder.calls[0], text)

    def assert_default_disabled(self):
        self.assert_propagates(SyntheticDecoder(error=self.make_error()), "{")

    def test_default_propagates_json_error(self):
        self.assert_default_disabled()

    def test_success_preserves_result_and_calls_decoder_once(self):
        for enabled in (False, True):
            for result in (None, False, 0, "answer", [], {}, object()):
                with self.subTest(enabled=enabled, result=result):
                    text = "synthetic input"
                    decoder = SyntheticDecoder(result=result)
                    with answer_format.worker_answers(enabled):
                        actual = answer_format.decode_answer(decoder, text)
                    self.assertIs(actual, result)
                    self.assertEqual(len(decoder.calls), 1)
                    self.assertIs(decoder.calls[0], text)

    def test_enabled_json_error_returns_only_public_marker(self):
        for text in ("", "{", "private answer data"):
            with self.subTest(text=text):
                decoder = SyntheticDecoder(error=self.make_error())
                with answer_format.worker_answers(True):
                    result = answer_format.decode_answer(decoder, text)
                self.assertEqual(result, {"format_error": "answer_json"})
                self.assertEqual(len(decoder.calls), 1)
                self.assertIs(decoder.calls[0], text)

    def test_only_literal_true_enables_handling(self):
        settings = (False, None, 0, 1, 1.0, "True", "true", [], {}, TruthyObject())
        for setting in settings:
            with self.subTest(setting=setting):
                decoder = SyntheticDecoder(error=self.make_error())
                with answer_format.worker_answers(setting):
                    self.assert_propagates(decoder, "{")

    def test_only_exact_str_receives_error_marker(self):
        inputs = (StringSubclass("{"), b"{", bytearray(b"{"), None, 1, [], {})
        with answer_format.worker_answers(True):
            for text in inputs:
                with self.subTest(text=text):
                    self.assert_propagates(SyntheticDecoder(error=self.make_error()), text)

    def test_non_string_success_is_forwarded_unchanged(self):
        text = object()
        result = object()
        decoder = SyntheticDecoder(result=result)
        with answer_format.worker_answers(True):
            self.assertIs(answer_format.decode_answer(decoder, text), result)
        self.assertEqual(len(decoder.calls), 1)
        self.assertIs(decoder.calls[0], text)

    def test_other_decoder_errors_propagate_in_both_modes(self):
        for enabled in (False, True):
            for error in (ValueError("bad value"), TypeError("bad type"),
                          RuntimeError("failed"), KeyboardInterrupt(), SystemExit(2)):
                with self.subTest(enabled=enabled, error=type(error).__name__):
                    with answer_format.worker_answers(enabled):
                        self.assert_propagates(SyntheticDecoder(error=error), "{")

    def test_nested_false_restores_outer_true(self):
        self.assert_default_disabled()
        with answer_format.worker_answers(True):
            with answer_format.worker_answers(False):
                self.assert_default_disabled()
            decoder = SyntheticDecoder(error=self.make_error())
            self.assertEqual(answer_format.decode_answer(decoder, "{"),
                             {"format_error": "answer_json"})
        self.assert_default_disabled()

    def test_nested_true_restores_outer_false(self):
        with answer_format.worker_answers(False):
            with answer_format.worker_answers(True):
                decoder = SyntheticDecoder(error=self.make_error())
                self.assertEqual(answer_format.decode_answer(decoder, "{"),
                                 {"format_error": "answer_json"})
            self.assert_default_disabled()
        self.assert_default_disabled()

    def test_normal_exit_restores_default(self):
        with answer_format.worker_answers(True):
            pass
        self.assert_default_disabled()

    def test_exception_exit_restores_default_and_preserves_exception(self):
        error = RuntimeError("body failed")
        with self.assertRaises(RuntimeError) as raised:
            with answer_format.worker_answers(True):
                raise error
        self.assertIs(raised.exception, error)
        self.assert_default_disabled()

    def test_nested_exception_restores_outer_setting(self):
        error = RuntimeError("nested body failed")
        with answer_format.worker_answers(True):
            with self.assertRaises(RuntimeError) as raised:
                with answer_format.worker_answers(False):
                    raise error
            self.assertIs(raised.exception, error)
            decoder = SyntheticDecoder(error=self.make_error())
            self.assertEqual(answer_format.decode_answer(decoder, "{"),
                             {"format_error": "answer_json"})
        self.assert_default_disabled()

    def test_propagated_decode_error_resets_scope(self):
        error = TypeError("decoder failed")
        with self.assertRaises(TypeError) as raised:
            with answer_format.worker_answers(True):
                answer_format.decode_answer(SyntheticDecoder(error=error), "{")
        self.assertIs(raised.exception, error)
        self.assert_default_disabled()

    def test_copied_context_preserves_setting_without_leaking(self):
        with answer_format.worker_answers(True):
            captured = contextvars.copy_context()
        self.assert_default_disabled()
        decoder = SyntheticDecoder(error=self.make_error())
        result = captured.run(answer_format.decode_answer, decoder, "{")
        self.assertEqual(result, {"format_error": "answer_json"})
        self.assertEqual(decoder.calls, ["{"])
        self.assert_default_disabled()

    def test_async_tasks_inherit_creation_context(self):
        async def decode_later():
            decoder = SyntheticDecoder(error=self.make_error())
            try:
                result = answer_format.decode_answer(decoder, "{")
            except json.JSONDecodeError as error:
                self.assertIs(error, decoder.error)
                result = "propagated"
            self.assertEqual(decoder.calls, ["{"])
            return result

        async def scenario():
            with answer_format.worker_answers(True):
                enabled_task = asyncio.create_task(decode_later())
                with answer_format.worker_answers(False):
                    disabled_task = asyncio.create_task(decode_later())
            return await asyncio.gather(enabled_task, disabled_task)

        self.assertEqual(asyncio.run(scenario()),
                         [{"format_error": "answer_json"}, "propagated"])
        self.assert_default_disabled()

    def test_concurrent_threads_keep_distinct_settings(self):
        barrier = threading.Barrier(2, timeout=5)
        observations = [None, None]

        def worker(index, enabled):
            decoder = SyntheticDecoder(error=self.make_error())
            try:
                self.assert_default_disabled()
                with answer_format.worker_answers(enabled):
                    barrier.wait()
                    try:
                        try:
                            result = answer_format.decode_answer(decoder, "{")
                        except json.JSONDecodeError as error:
                            self.assertIs(error, decoder.error)
                            result = "propagated"
                    finally:
                        barrier.wait()
                self.assert_default_disabled()
                observations[index] = (result, decoder.calls)
            except BaseException as error:
                observations[index] = error
                barrier.abort()

        threads = [threading.Thread(target=contextvars.Context().run,
                                    args=(worker, index, enabled), daemon=True)
                   for index, enabled in enumerate((True, False))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        if any(thread.is_alive() for thread in threads):
            barrier.abort()
        self.assertFalse(any(thread.is_alive() for thread in threads),
                         "Worker threads did not finish")
        self.assertEqual(observations,
                         [({"format_error": "answer_json"}, ["{"]),
                          ("propagated", ["{"])])
        self.assert_default_disabled()

    def test_enabled_scope_does_not_patch_standard_json_decoder(self):
        original_loads = json.loads
        original_decode = json.JSONDecoder.decode
        with answer_format.worker_answers(True):
            self.assertIs(json.loads, original_loads)
            self.assertIs(json.JSONDecoder.decode, original_decode)
            with self.assertRaises(json.JSONDecodeError):
                json.loads("{")
        self.assertIs(json.loads, original_loads)
        self.assertIs(json.JSONDecoder.decode, original_decode)
