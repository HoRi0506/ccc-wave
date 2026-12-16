from pathlib import Path
import tempfile
import unittest

from cgroup_path import ancestors
from memory_pressure import linux_capacity


class NestedMemory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.group = self.base/'group'
        self.member = self.base/'membership'
        self.host = self.base/'meminfo'
        self.member.write_text('8:cpu:/misc\n0::/team/worker\n')
        self.host.write_text('MemAvailable: 80 kB\nMemTotal: 100 kB\n')
        self.team = self.group/'team'
        self.worker = self.team/'worker'
        self.worker.mkdir(parents=True)

    def level(self):
        return linux_capacity(self.host, self.group, self.member)

    @staticmethod
    def set_usage(folder, limit, used):
        (folder/'memory.max').write_text(str(limit))
        (folder/'memory.current').write_text(str(used))

    def test_constraints_at_any_level(self):
        self.set_usage(self.team, 100, 90)
        self.assertEqual(self.level(), 2)
        self.set_usage(self.worker, 100, 91)
        self.assertEqual(self.level(), 1)
        self.set_usage(self.worker, 'max', 91)
        self.set_usage(self.team, 100, 92)
        self.assertEqual(self.level(), 1)
        self.member.write_text('0::/unavailable')
        self.assertEqual(self.level(), 2)
        self.set_usage(self.group, 100, 95)
        self.assertEqual(self.level(), 1)

    def test_no_link_or_escape(self):
        self.set_usage(self.base, 100, 99)
        (self.group/'link').symlink_to(self.base, target_is_directory=True)
        for name in ('/link','/..','/../group','//bad','/a/','/a/./b'):
            self.member.write_text('0::'+name)
            self.assertEqual(self.level(), 2)
        self.member.write_text('0::/team')
        (self.team/'memory.max').symlink_to(self.base/'memory.max')
        (self.team/'memory.current').write_text('99')
        self.assertEqual(self.level(), 2)

    def test_malformed_membership(self):
        for data in ('0::/x\n0::/y', '0::/a\x00b', '0::'+'/t'*65, None):
            self.assertEqual(ancestors(data), [])
