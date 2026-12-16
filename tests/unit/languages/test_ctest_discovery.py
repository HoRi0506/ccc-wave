import tempfile
from pathlib import Path
import unittest

from check_readiness import inventory
from ctest_discovery import discover, MAX_BYTES


class Discovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, subdir, source):
        folder = self.root/subdir
        folder.mkdir(parents=True, exist_ok=True)
        (folder/'CMakeLists.txt').write_text(source)

    def test_nested_dynamic_and_duplicate(self):
        self.write('', 'include(CTest)\nadd_subdirectory("test suite")\nadd_subdirectory("test suite")')
        self.write('test suite','GTEST_DISCOVER_TESTS(unit)\nadd_subdirectory(more)')
        self.write('test suite/more','add_test(NAME case COMMAND app)')
        result = inventory(self.root, {'native'})
        self.assertEqual(result['ctest'], dict(hints=['direct','dynamic','enabled','nested'],
                                               limited=False,directories=3))
        self.assertTrue(result['confirm'])
        self.assertFalse(result['tests_run'])

    def test_noncommands(self):
        self.write('', '# add_test(false)\n#[=[\nadd_test(fake)\n]=]\n'
                       'message("x\nadd_test(fake)\n")\nmessage([[\nadd_test(fake)\n]])')
        self.assertEqual(discover(self.root)['hints'], [])

    def test_no_escape(self):
        self.write('outside','add_test(NAME secret COMMAND app)')
        self.write('src','add_subdirectory(../outside)\nadd_subdirectory(link)\n'
                         'add_subdirectory(${UNKNOWN})\nadd_subdirectory(/tmp)')
        (self.root/'src/link').symlink_to(self.root/'outside',target_is_directory=True)
        self.assertEqual(discover(self.root/'src'),dict(hints=['nested'],limited=True,directories=1))

    def test_byte_budget(self):
        self.write('', ' '*MAX_BYTES+'\nadd_test(NAME hidden COMMAND test)')
        self.assertTrue(discover(self.root)['limited'])
        self.assertEqual(discover(self.root)['hints'],[])
