import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from memory_pressure import linux_capacity
from session_capacity import extra_slot
from ready_queue import run_ready
from unit import RUNTIME


class SessionCapacity(unittest.TestCase):
    def test_process_exit_releases_slot(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, HOME=home):
            code = ('from session_capacity import extra_slot\n'
                    'with extra_slot() as ok:\n'
                    '    print(ok,flush=True)\n'
                    '    input()')
            with subprocess.Popen([sys.executable, '-B', '-c', code], cwd=RUNTIME,
                                  text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                try:
                    self.assertEqual(proc.stdout.readline().strip(), 'True')
                    with extra_slot() as granted:
                        self.assertFalse(granted)
                    self.assertEqual(run_ready({1: (),2: ()}, {}, lambda n,_: n,
                                               Event(), slot=extra_slot), [1,2])
                finally:
                    proc.kill()
            with extra_slot() as granted:
                self.assertTrue(granted)

    def test_host_or_container_pressure(self):
        with tempfile.TemporaryDirectory() as folder:
            group = Path(folder)
            host = group/'meminfo'
            host.write_text('MemTotal: 100 kB\nMemAvailable: 80 kB\n')
            (group/'memory.max').write_text('1000\n')
            (group/'memory.current').write_text('901\n')
            self.assertEqual(linux_capacity(host,group),1)
            (group/'memory.current').write_text('900')
            self.assertEqual(linux_capacity(host,group),2)
            (group/'memory.max').write_text('max')
            self.assertEqual(linux_capacity(host,group),2)
            host.write_text('MemTotal: 100 kB\nMemAvailable: 3 kB\n')
            self.assertEqual(linux_capacity(host,group),1)
