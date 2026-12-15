import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
"""Contract tests for the public dashboard target description."""

import unittest

from target_scope import describe


class DescribeContractTests(unittest.TestCase):
    def assert_description(self, files, expected):
        result = describe(files)
        self.assertIsInstance(result, list)
        self.assertEqual(len(result), 3)
        for value in result:
            self.assertIs(type(value), int)
        self.assertEqual(result, expected)

    def test_extended_names_are_opt_in_and_match_exactly(self):
        for i, name in enumerate(['sol_cost.py', 'opus_cost.py', 'test_cost.py',
                                  'call_cost.py', 'pulse.py', 'test_call_cost.py']):
            path = 'private/wave/' + name
            self.assertEqual(describe([path]), [10, 20, 1])
            self.assertEqual(describe([path], names=True), [10, 40 + i, 1])
            self.assertEqual(describe(['client_' + name], names=True), [0, 20, 1])
        self.assertEqual(describe(['tests/conftest.py'], names=True), [2, 59, 1])
        self.assertEqual(describe(['pulse.py', 'plan.py'], names=True), [0, 20, 2])
        self.assertEqual(describe(['고객/비공개.py'], names=True), [0, 20, 1])

    def test_every_folder_index(self):
        folders = [
            '', 'src', 'tests', 'app', 'lib', 'api', 'web', 'server',
            'client', 'dashboard', 'wave', 'scripts', 'tools',
        ]
        for index, folder in enumerate(folders):
            with self.subTest(folder=folder):
                prefix = folder + '/' if folder else ''
                self.assert_description([prefix + 'private.unknown'], [index, 0, 1])
                self.assert_description(
                    [prefix + 'private.py', prefix + 'another.py'],
                    [index, 20, 2],
                )
                if folder:
                    self.assert_description(
                        ['secret/' + folder + '/private.py',
                         'other/deep/' + folder + '/another.py'],
                        [index, 20, 2],
                    )

    def test_every_exact_basename_index(self):
        basenames = [
            'main.py', 'app.py', 'main.rs', 'lib.rs', 'mod.rs',
            'main.cpp', 'main.c', 'Main.java', 'index.js', 'app.js',
            'style.css', 'index.html', 'main.go', 'index.ts',
        ]
        for index, basename in enumerate(basenames, start=1):
            with self.subTest(basename=basename):
                self.assert_description([basename], [0, index, 1])
                self.assert_description(
                    ['private/src/' + basename], [1, index, 1]
                )

    def test_every_extension_index_for_single_and_multiple_files(self):
        extensions = [
            '.py', '.rs', '.cpp', '.c', '.java', '.js', '.css',
            '.html', '.go', '.ts', '.tsx', '.hpp', '.h',
        ]
        for index, extension in enumerate(extensions, start=20):
            with self.subTest(extension=extension):
                self.assert_description(
                    ['src/private' + extension], [1, index, 1]
                )
                self.assert_description(
                    ['src/private' + extension, 'src/another' + extension],
                    [1, index, 2],
                )

    def test_exact_basename_mapping_falls_back_for_multiple_files(self):
        cases = [
            ('main.py', '.py', 20),
            ('app.py', '.py', 20),
            ('main.rs', '.rs', 21),
            ('lib.rs', '.rs', 21),
            ('mod.rs', '.rs', 21),
            ('main.cpp', '.cpp', 22),
            ('main.c', '.c', 23),
            ('Main.java', '.java', 24),
            ('index.js', '.js', 25),
            ('app.js', '.js', 25),
            ('style.css', '.css', 26),
            ('index.html', '.html', 27),
            ('main.go', '.go', 28),
            ('index.ts', '.ts', 29),
        ]
        for basename, extension, kind in cases:
            with self.subTest(basename=basename):
                self.assert_description(
                    ['src/' + basename, 'src/private' + extension],
                    [1, kind, 2],
                )
                self.assert_description(
                    ['src/' + basename, 'nested/src/' + basename],
                    [1, kind, 2],
                )

    def test_every_supported_count(self):
        for count in range(1, 9):
            with self.subTest(count=count):
                files = ['src/private_{}.py'.format(i) for i in range(count)]
                self.assert_description(files, [1, 20, count])

    def test_immediate_parent_controls_folder(self):
        cases = [
            (['private.py'], [0, 20, 1]),
            (['private/another.py'], [0, 20, 1]),
            (['src/private/another.py'], [0, 20, 1]),
            (['src/tests/private.py'], [2, 20, 1]),
            (['tests/src/private.py'], [1, 20, 1]),
            (['src/private.py', 'tests/another.py'], [0, 20, 2]),
            (['src/private.py', 'another.py'], [0, 20, 2]),
            (['private/src/first.py', 'other/src/second.py'], [1, 20, 2]),
            (['private/first.py', 'private/second.py'], [0, 20, 2]),
            (['Src/private.py'], [0, 20, 1]),
            (['src/private.py', 'SRC/another.py'], [0, 20, 2]),
        ]
        for files, expected in cases:
            with self.subTest(files=files):
                self.assert_description(files, expected)

    def test_mixed_kinds_and_unknown_extensions(self):
        cases = [
            (['src/main.py', 'src/main.rs'], [1, 0, 2]),
            (['src/private.py', 'src/another.js'], [1, 0, 2]),
            (['src/private.py', 'src/another.unknown'], [1, 0, 2]),
            (['src/private.py', 'src/another'], [1, 0, 2]),
            (['src/private.unknown', 'src/another.unknown'], [1, 0, 2]),
            (['src/private', 'src/another'], [1, 0, 2]),
            (['src/main.py', 'tests/main.rs'], [0, 0, 2]),
            (['src/main.py', 'src/app.py'], [1, 20, 2]),
            (['private'], [0, 0, 1]),
            (['private.txt'], [0, 0, 1]),
        ]
        for files, expected in cases:
            with self.subTest(files=files):
                self.assert_description(files, expected)

    def test_case_sensitive_basename_and_extension_comparisons(self):
        cases = [
            (['src/Main.py'], [1, 20, 1]),
            (['src/App.py'], [1, 20, 1]),
            (['src/main.java'], [1, 24, 1]),
            (['src/Index.js'], [1, 25, 1]),
            (['src/main.PY'], [1, 0, 1]),
            (['src/private.TSX'], [1, 0, 1]),
            (['src/private.py', 'src/another.PY'], [1, 0, 2]),
            (['src/private.PY', 'src/another.PY'], [1, 0, 2]),
        ]
        for files, expected in cases:
            with self.subTest(files=files):
                self.assert_description(files, expected)

    def test_only_final_suffix_and_entire_basename_are_used(self):
        cases = [
            (['src/private.backup.py'], [1, 20, 1]),
            (['src/main.backup.py'], [1, 20, 1]),
            (['src/private.py.txt'], [1, 0, 1]),
            (['src/private.d.ts'], [1, 29, 1]),
            (['src/.py'], [1, 0, 1]),
            (['src/.private.py'], [1, 20, 1]),
            (['src/notmain.py'], [1, 20, 1]),
            (['src/main.py/private.rs'], [0, 21, 1]),
            (['src/first.archive.py', 'src/second.py'], [1, 20, 2]),
            (['src/first.py.txt', 'src/second.txt'], [1, 0, 2]),
        ]
        for files, expected in cases:
            with self.subTest(files=files):
                self.assert_description(files, expected)

    def test_non_ascii_private_names(self):
        self.assert_description(['비밀/고객정보.py'], [0, 20, 1])
        self.assert_description(['개인/src/고객정보.py'], [1, 20, 1])
        self.assert_description(
            ['개인/src/고객정보.py', '秘密/src/鍵.py'], [1, 20, 2]
        )
        self.assert_description(
            ['비밀/고객정보.tsx', '秘密/鍵.tsx'], [0, 30, 2]
        )
        self.assert_description(['src/秘密.未知'], [1, 0, 1])


if __name__ == '__main__':
    unittest.main()
