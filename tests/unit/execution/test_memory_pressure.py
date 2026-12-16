from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from memory_limit import capacity
from memory_pressure import live_capacity, linux_memory
from ready_queue import run_ready


class PressureTests(unittest.TestCase):
    def test_limits(self):
        self.assertEqual(capacity(None, 10, 100), 2)
        self.assertEqual(capacity(None, 9, 100), 1)
        for level in (2, 4):
            self.assertEqual(capacity(level, None, None), 1)
        self.assertEqual(capacity(None, -1, 100), 2)
        self.assertEqual(capacity(2.0, False, 10), 2)

    def test_local_metrics(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'meminfo'
            path.write_text('MemTotal: 100 kB\nMemAvailable: 7 kB\n')
            self.assertEqual(linux_memory(path), (7168, 102400))
        with patch('memory_pressure.sys.platform', 'darwin'):
            with patch('memory_pressure.mac_level', return_value=4):
                self.assertEqual(live_capacity(), 1)
            with patch('memory_pressure.mac_level', side_effect=OSError):
                self.assertEqual(live_capacity(), 2)

    def test_throttle_then_resume(self):
        # Lane 2 is not submitted until lane 1 returns. Lanes 2 and 3 can overlap.
        allowed = iter([1, 2])
        released = Event()
        history = []

        def work(lane, inputs):
            if lane == 2:
                self.assertTrue(released.wait(5))
            history.append(lane)
            if lane == 3:
                released.set()
            return lane

        result = run_ready({1: (), 2: (), 3: ()}, {}, work, Event(), capacity=lambda: next(allowed))
        self.assertEqual(history, [1, 3, 2])
        self.assertEqual(result, [1, 2, 3])
