import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from check_payload import archive_files
from payload_diff import compare


class PayloadTests(unittest.TestCase):
    def test_paths(self):
        expected = {'z': '1', 'x': '1', 'ä': '1', 'b': '2', 'a': '1'}
        actual = {'x': '1', 'b': '1', 'a': '2', 'r': '1'}
        self.assertEqual(compare(expected, actual), {
            'missing': ['z', 'ä'], 'changed': ['a', 'b'], 'extra': ['r']})
        self.assertEqual(compare({}, {}), {'missing': [], 'changed': [], 'extra': []})

    def test_untrusted_manifest_and_duplicate(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'test.tar'
            for count, reason in [(1, 'manifest'), (2, 'duplicate')]:
                with tarfile.open(path, 'w') as archive:
                    for name in ['manifest.json'] + ['payload/a'] * count:
                        raw = json.dumps({}).encode()
                        member = tarfile.TarInfo(name)
                        member.size = len(raw)
                        archive.addfile(member, io.BytesIO(raw))
                with self.assertRaisesRegex(ValueError, reason):
                    archive_files(path)
