"""Presence tests."""

import hashlib
import json
import os
import pathlib
import socket
import unittest
from unittest import mock

import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]/"wave"))
import presence

EP = "/tmp/ccc-presence.sock"
ENV = {"CODEX_THREAD_ID": "thread-1"}


def expected(endpoint, session):
    key = hashlib.sha256(os.fsencode(endpoint)).digest()
    alias = hashlib.blake2s(os.fsencode(session), key=key, digest_size=8,
                            person=b"ccc-sess").hexdigest()
    return ('{"presence":"%s"}' % alias).encode("ascii")


class RegisterTests(unittest.TestCase):
    def run_register(self, env, endpoint=EP, sent=None, error=None,
                     create_error=None):
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(presence.socket, "socket") as factory:
            ctx = factory.return_value
            ctx.__exit__.return_value = False
            sock = ctx.__enter__.return_value
            if create_error is not None:
                factory.side_effect = create_error
            if error is not None:
                sock.sendto.side_effect = error
            else:
                sock.sendto.side_effect = (
                    lambda data, addr: len(data) if sent is None else sent)
            result = presence.register(endpoint)
        return result, factory, sock

    def assert_sent(self, env, session, endpoint=EP):
        ok, factory, sock = self.run_register(env, endpoint)
        self.assertIs(ok, True)
        factory.assert_called_once_with(socket.AF_UNIX, socket.SOCK_DGRAM)
        sock.setblocking.assert_called_once_with(False)
        sock.sendto.assert_called_once_with(expected(endpoint, session),
                                            endpoint)
        factory.return_value.__exit__.assert_called_once()
        return sock.sendto.call_args[0][0]

    def test_thread_has_priority(self):
        self.assert_sent({"CODEX_THREAD_ID": "t-1", "CCC_SESSION_ID": "c-1"},
                         "t-1")

    def test_fallback_when_thread_empty_or_unset(self):
        self.assert_sent({"CODEX_THREAD_ID": "", "CCC_SESSION_ID": "c-1"},
                         "c-1")
        self.assert_sent({"CCC_SESSION_ID": "c-1"}, "c-1")

    def test_whitespace_thread_is_rejected_without_fallback(self):
        ok, factory, _ = self.run_register(
            {"CODEX_THREAD_ID": " \t\n", "CCC_SESSION_ID": "c-1"})
        self.assertIs(ok, False)
        factory.assert_not_called()

    def test_missing_or_blank_sessions(self):
        for env in ({}, {"CODEX_THREAD_ID": "", "CCC_SESSION_ID": ""},
                    {"CCC_SESSION_ID": "   "},
                    {"CODEX_THREAD_ID": "", "CCC_SESSION_ID": "\t"}):
            with self.subTest(env=env):
                ok, factory, _ = self.run_register(env)
                self.assertIs(ok, False)
                factory.assert_not_called()

    def test_hash_uses_unstripped_session(self):
        payload = self.assert_sent({"CODEX_THREAD_ID": " t-1\n"}, " t-1\n")
        self.assertNotEqual(payload, expected(EP, "t-1"))

    def test_exact_payload_and_no_raw_leak(self):
        payload = self.assert_sent(ENV, "thread-1")
        payload.decode("ascii")
        obj = json.loads(payload)
        self.assertEqual(list(obj), ["presence"])
        self.assertRegex(obj["presence"], r"\A[0-9a-f]{16}\Z")
        self.assertNotIn(b" ", payload)
        self.assertNotIn(b"thread-1", payload)
        self.assertNotIn(os.fsencode(EP), payload)
        other = expected("/tmp/other.sock", "thread-1")
        self.assertNotEqual(payload, other)

    def test_invalid_endpoints(self):
        bad = [b"/tmp/x", None, 1, pathlib.PurePosixPath("/tmp/x"), "",
               "tmp/x", " /tmp/x", "/tmp/x\x00y", "/\ud800",
               "/" + "a" * 103, "/" + "\u00e9" * 52]
        for endpoint in bad:
            with self.subTest(endpoint=repr(endpoint)):
                ok, factory, _ = self.run_register(ENV, endpoint)
                self.assertIs(ok, False)
                factory.assert_not_called()

    def test_endpoint_length_boundary(self):
        self.assert_sent(ENV, "thread-1", "/" + "a" * 102)
        self.assert_sent(ENV, "thread-1", "/" + "\u00e9" * 51)

    def test_partial_send_is_false(self):
        size = len(expected(EP, "thread-1"))
        for sent in (0, size - 1):
            with self.subTest(sent=sent):
                ok, factory, _ = self.run_register(ENV, sent=sent)
                self.assertIs(ok, False)
                factory.return_value.__exit__.assert_called_once()

    def test_send_errors_are_false_and_closed(self):
        for exc in (BlockingIOError(), ConnectionRefusedError(),
                    FileNotFoundError(), OSError(), ValueError(),
                    TypeError()):
            with self.subTest(exc=type(exc).__name__):
                ok, factory, _ = self.run_register(ENV, error=exc)
                self.assertIs(ok, False)
                factory.return_value.__exit__.assert_called_once()

    def test_socket_creation_error(self):
        ok, factory, _ = self.run_register(ENV, create_error=OSError("no"))
        self.assertIs(ok, False)
        factory.assert_called_once()

    def test_other_exceptions_propagate(self):
        with self.assertRaises(RuntimeError):
            self.run_register(ENV, error=RuntimeError("boom"))


if __name__ == "__main__":
    unittest.main()
