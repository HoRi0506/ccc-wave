import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import session_capacity


_CHILD = r"""
import os
import sys

sys.path.insert(0, sys.argv[1])
from session_capacity import extra_slot

for line in sys.stdin:
    command = line.rstrip("\n")
    if command == "quit":
        break
    if command != "acquire":
        raise RuntimeError("unexpected idle command: " + repr(command))
    with extra_slot() as acquired:
        if type(acquired) is not bool:
            raise TypeError("extra_slot must yield bool")
        print("acquired" if acquired else "denied", flush=True)
        if acquired:
            action = sys.stdin.readline()
            if not action:
                break
            action = action.rstrip("\n")
            if action == "crash":
                os._exit(23)
            if action != "release":
                raise RuntimeError("unexpected owner command: " + repr(action))
    if acquired:
        print("released", flush=True)
"""


class SessionRestartTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        home_patch = patch.dict(os.environ, {"HOME": self.home.name})
        home_patch.start()
        self.addCleanup(home_patch.stop)

    def _start(self):
        module_dir = str(Path(session_capacity.__file__).resolve().parent)
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", _CHILD, module_dir],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=os.environ.copy(),
        )
        self.addCleanup(self._reap, process)
        return process

    @staticmethod
    def _reap(process):
        try:
            process.kill()
        finally:
            try:
                process.communicate()
            finally:
                try:
                    process.stdin.close()
                finally:
                    process.stdout.close()

    @staticmethod
    def _send(process, command):
        process.stdin.write(command + "\n")
        process.stdin.flush()

    def _command(self, process, command, expected):
        self._send(process, command)
        self.assertEqual(process.stdout.readline(), expected + "\n")

    def _assert_exit(self, process, expected):
        output = process.stdout.read()
        returncode = process.wait()
        self.assertEqual(returncode, expected, output)
        self.assertEqual(output, "")

    def _finish(self, process):
        self._send(process, "quit")
        self._assert_exit(process, 0)

    def _restart_cycle(self, crash):
        session_a = self._start()
        session_b = self._start()
        self._command(session_a, "acquire", "acquired")
        self._command(session_b, "acquire", "denied")

        if crash:
            self._send(session_a, "crash")
            self._assert_exit(session_a, 23)
        else:
            self._command(session_a, "release", "released")
            self._finish(session_a)

        self._command(session_b, "acquire", "acquired")
        restarted_a = self._start()
        self._command(restarted_a, "acquire", "denied")
        self._command(session_b, "release", "released")
        self._command(restarted_a, "acquire", "acquired")
        self._command(restarted_a, "release", "released")
        self._finish(restarted_a)
        self._finish(session_b)

    def test_restart_after_normal_return(self):
        self._restart_cycle(crash=False)

    def test_restart_after_abrupt_exit(self):
        self._restart_cycle(crash=True)

    def test_external_exclusive_lock_and_owned_shared_lock(self):
        slot_dir = (
            Path(self.home.name)
            / "Library"
            / "Application Support"
            / "CCC"
            / "parallel-slot"
        )
        slot_dir.mkdir(parents=True)
        slot_dir.chmod(0o700)
        lock_path = slot_dir / ".runner.lock"
        with lock_path.open("a+b") as external_lock:
            lock_path.chmod(0o600)
            fcntl.flock(external_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                session_b = self._start()
                self._command(session_b, "acquire", "denied")
            finally:
                fcntl.flock(external_lock.fileno(), fcntl.LOCK_UN)

            self._command(session_b, "acquire", "acquired")
            with lock_path.open("rb") as shared_contender:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(
                        shared_contender.fileno(),
                        fcntl.LOCK_SH | fcntl.LOCK_NB,
                    )
            self._command(session_b, "release", "released")
            self._finish(session_b)


if __name__ == "__main__":
    unittest.main()
