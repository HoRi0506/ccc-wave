"""Shared workers, engine build and capacity mocks for the queue host tests."""
import contextlib
import ctypes
from pathlib import Path
import subprocess
import sys
import threading
from unittest import mock

import session_capacity

ROOT = Path(__file__).resolve().parents[3]
EXPORT = "ccc_queue_replay"


class Signal(threading.Event):
    def require(self):
        if not self.wait(5):
            raise TimeoutError("worker rendezvous did not complete")


class Worker:
    """Record each launch, then run that lane's steps; an exception step is raised."""

    def __init__(self, steps=None):
        self.steps, self.calls, self.deltas = steps or {}, [], []
        self.seen, self.inputs = {}, {}

    def __call__(self, lane, inputs):
        self.calls.append(lane)
        self.deltas.append(1)
        self.seen[lane], self.inputs[lane] = dict(inputs), inputs
        try:
            for step in self.steps.get(lane, ()):
                if isinstance(step, Exception):
                    raise step
                step()
            inputs[99] = "local"
            return lane * 10
        finally:
            self.deltas.append(-1)


def encode(done, busy, lane, status=0):
    return done | (busy << 8) | (lane << 16) | (status << 20)


def build_engine(directory):
    suffix = ".dylib" if sys.platform == "darwin" else ".so"
    output = str(Path(directory) / ("libqueue_engine" + suffix))
    command = ["rustc", "--edition=2024", "--crate-type", "cdylib", "src/lib.rs", "-o", output]
    built = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=300)
    if built.returncode:
        raise AssertionError("rustc failed: " + built.stderr)
    function = getattr(ctypes.CDLL(output), EXPORT)
    function.argtypes = [ctypes.c_int64] * 8
    function.restype = ctypes.c_int64
    return function


@contextlib.contextmanager
def three_sessions():
    """Grant a third session; yield the exact callable installed as extra_slot."""
    slot = mock.Mock(side_effect=lambda *args, **kwargs: contextlib.nullcontext(True))
    with mock.patch.object(session_capacity, "extra_slot", slot), \
            mock.patch.object(session_capacity, "parallel_limit", return_value=3):
        yield slot
