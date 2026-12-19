import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from threading import Barrier

import response_decode as rd


class Recorder:
    def __init__(self, function=json.loads):
        self.function = function
        self.calls = []

    def __call__(self, raw):
        self.calls.append(raw)
        return self.function(raw)


class ResponseDecodeTests(unittest.TestCase):
    def test_scope_reuse_and_reset(self):
        raw, decoder = b'{"n": 1}', Recorder()
        self.assertIsNone(rd.peek(raw, decoder))
        self.assertEqual(decoder.calls, [])
        self.assertIsNot(rd.decode(raw, decoder), rd.decode(raw, decoder))
        with rd.scope():
            value = rd.decode(raw, decoder)
            self.assertIs(rd.decode(raw, decoder), value)
            self.assertIs(rd.peek(raw, decoder), value)
        self.assertIsNone(rd.peek(raw, decoder))
        self.assertIsNot(rd.decode(raw, decoder), value)
        with self.assertRaisesRegex(RuntimeError, "scope failure"):
            with rd.scope():
                rd.decode(raw, decoder)
                raise RuntimeError("scope failure")
        self.assertIsNone(rd.peek(raw, decoder))
        rd.decode(raw, decoder)
        self.assertEqual(len(decoder.calls), 6)

    def test_lines_reuse_and_mode_switch(self):
        decoder = Recorder()
        with rd.scope():
            raw = b'1\n2\r\n'
            value = rd.decode(raw, decoder, lines=True)
            self.assertEqual(value, [1, 2])
            self.assertIs(rd.decode(raw, decoder, lines=True), value)
            self.assertIsNone(rd.peek(raw, decoder))
            raw = b'1'
            self.assertEqual(rd.decode(raw, decoder), 1)
            self.assertEqual(rd.decode(raw, decoder, lines=True), [1])
            self.assertIsNone(rd.peek(raw, decoder))
            self.assertEqual(rd.decode(raw, decoder), 1)
        self.assertEqual(len(decoder.calls), 5)

    def test_equal_distinct_bytes_miss(self):
        raw, decoder = b'{"n": 1}', Recorder()
        equal = bytes(bytearray(raw))
        self.assertEqual(raw, equal)
        self.assertIsNot(raw, equal)
        with rd.scope():
            first = rd.decode(raw, decoder)
            self.assertIsNone(rd.peek(equal, decoder))
            self.assertIs(rd.peek(raw, decoder), first)
            self.assertIsNot(rd.decode(equal, decoder), first)
            self.assertIsNone(rd.peek(raw, decoder))
            rd.decode(raw, decoder)
        self.assertEqual(len(decoder.calls), 3)

    def test_decoder_identity_and_single_slot(self):
        raw, first, second = b'{}', Recorder(), Recorder()
        with rd.scope():
            value = rd.decode(raw, first)
            self.assertIsNone(rd.peek(raw, second))
            self.assertIs(rd.peek(raw, first), value)
            self.assertIsNot(rd.decode(raw, second), value)
            self.assertIsNone(rd.peek(raw, first))
            rd.decode(raw, first)
        self.assertEqual(len(first.calls), 2)
        self.assertEqual(len(second.calls), 1)

    def test_failures_propagate_and_are_not_cached(self):
        error = ValueError("decode failure")
        def fail(raw):
            raise error
        decoder, previous, raw = Recorder(fail), Recorder(), b'bad'
        with rd.scope():
            rd.decode(b'{}', previous)
            for _ in range(2):
                with self.assertRaises(ValueError) as caught:
                    rd.decode(raw, decoder)
                self.assertIs(caught.exception, error)
                self.assertIsNone(rd.peek(b'{}', previous))
                self.assertIsNone(rd.peek(raw, decoder))
        self.assertEqual(len(decoder.calls), 2)
        decoder = Recorder()
        with rd.scope():
            for _ in range(2):
                with self.assertRaises(json.JSONDecodeError):
                    rd.decode(b'1\nbad', decoder, lines=True)
        self.assertEqual(decoder.calls, [b'1', b'bad', b'1', b'bad'])

    def test_copied_context_is_closed_on_success_and_error(self):
        for fail in (False, True):
            raw, decoder = b'{}', Recorder()
            try:
                with rd.scope():
                    rd.decode(raw, decoder)
                    copied = copy_context()
                    if fail:
                        raise RuntimeError("leave")
            except RuntimeError:
                self.assertTrue(fail)
            self.assertIsNone(copied.run(rd.peek, raw, decoder))
            first = copied.run(rd.decode, raw, decoder)
            self.assertIsNot(copied.run(rd.decode, raw, decoder), first)
            self.assertIsNone(copied.run(rd.peek, raw, decoder))
            self.assertEqual(len(decoder.calls), 3)

    def test_close_during_decode_cannot_repopulate(self):
        manager = rd.scope()
        manager.__enter__()
        copied, calls, raw = copy_context(), [], b'x'
        def decoder(value):
            calls.append(value)
            if len(calls) == 1:
                manager.__exit__(None, None, None)
            return object()
        rd.decode(raw, decoder)
        self.assertIsNone(copied.run(rd.peek, raw, decoder))
        first = copied.run(rd.decode, raw, decoder)
        self.assertIsNot(copied.run(rd.decode, raw, decoder), first)
        self.assertIsNone(copied.run(rd.peek, raw, decoder))
        self.assertEqual(len(calls), 3)

    def test_nested_scopes_are_independent(self):
        raw, decoder = b'{}', Recorder()
        with rd.scope():
            outer = rd.decode(raw, decoder)
            with self.assertRaisesRegex(RuntimeError, "inner"):
                with rd.scope():
                    inner = rd.decode(raw, decoder)
                    self.assertIsNot(inner, outer)
                    self.assertIs(rd.decode(raw, decoder), inner)
                    raise RuntimeError("inner")
            self.assertIs(rd.peek(raw, decoder), outer)
            self.assertIs(rd.decode(raw, decoder), outer)
        self.assertEqual(len(decoder.calls), 2)

    def test_foreign_copied_contexts_bypass_active_and_closed_holder(self):
        raw, decoder = b'x', Recorder(lambda value: object())
        def exercise(contexts):
            barrier = Barrier(3)
            def work():
                barrier.wait(timeout=5)
                self.assertIsNone(rd.peek(raw, decoder))
                first = rd.decode(raw, decoder)
                second = rd.decode(raw, decoder)
                self.assertIsNot(first, second)
                self.assertIsNone(rd.peek(raw, decoder))
                return first
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(context.run, work) for context in contexts]
                barrier.wait(timeout=5)
                results = [future.result(timeout=5) for future in futures]
            self.assertIsNot(results[0], results[1])
        with rd.scope():
            parent = rd.decode(raw, decoder)
            contexts = [copy_context(), copy_context()]
            exercise(contexts)
            self.assertIs(rd.peek(raw, decoder), parent)
            self.assertIs(rd.decode(raw, decoder), parent)
        exercise(contexts)
        self.assertEqual(len(decoder.calls), 9)

    def test_parallel_thread_scopes_cache_independently(self):
        raw, decoder, barrier = b'x', Recorder(lambda value: object()), Barrier(2)
        def work():
            with rd.scope():
                first = rd.decode(raw, decoder)
                barrier.wait(timeout=5)
                self.assertIs(rd.decode(raw, decoder), first)
                self.assertIs(rd.peek(raw, decoder), first)
                return first
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(work) for _ in range(2)]
            results = [future.result(timeout=5) for future in futures]
        self.assertIsNot(results[0], results[1])
        self.assertEqual(len(decoder.calls), 2)

    def test_size_boundaries_and_uncacheable_inputs_clear_slot(self):
        decoder = Recorder(lambda value: object())
        with rd.scope():
            for raw in (b'x', b'x' * (8 * 1024 * 1024)):
                first = rd.decode(raw, decoder)
                self.assertIs(rd.decode(raw, decoder), first)
            for raw in (bytearray(b'x'), b'x' * (8 * 1024 * 1024 + 1), b'', 'x'):
                cached_raw = b'cached'
                rd.decode(cached_raw, decoder)
                first = rd.decode(raw, decoder)
                self.assertIsNone(rd.peek(cached_raw, decoder))
                self.assertIsNot(rd.decode(raw, decoder), first)
                self.assertIsNone(rd.peek(raw, decoder))
        self.assertEqual(len(decoder.calls), 14)

    def test_empty_and_blank_lines_preserve_splitlines_behavior(self):
        decoder = Recorder(lambda value: value)
        with rd.scope():
            first = rd.decode(b'', decoder, lines=True)
            self.assertEqual(first, [])
            self.assertIsNot(rd.decode(b'', decoder, lines=True), first)
            raw = b'\n\r\nx\n'
            value = rd.decode(raw, decoder, lines=True)
            self.assertEqual(value, [b'', b'', b'x'])
            self.assertIs(rd.decode(raw, decoder, lines=True), value)
        self.assertEqual(decoder.calls, [b'', b'', b'x'])
        with self.assertRaises(json.JSONDecodeError):
            rd.decode(b'\n', json.loads, lines=True)

    def test_null_is_not_cached(self):
        raw, decoder = b'null', Recorder()
        with rd.scope():
            rd.decode(b'{}', decoder)
            self.assertIsNone(rd.decode(raw, decoder))
            self.assertIsNone(rd.peek(b'{}', decoder))
            self.assertIsNone(rd.peek(raw, decoder))
            self.assertIsNone(rd.decode(raw, decoder))
        self.assertEqual(len(decoder.calls), 3)
