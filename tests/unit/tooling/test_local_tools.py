import contextlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import bundle
from archive_bytes import encode
from storage_report import report
from storage_totals import summarize


class LocalTools(unittest.TestCase):
    def test_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            run = base / 'run'
            run.mkdir()
            (run / 'private').write_bytes(b'123')
            (run / 'link').symlink_to(base)
            os.link(run / 'private', run / 'duplicate')
            data = report([run, run], base)
            self.assertEqual(data['run']['files'], 1)
            self.assertEqual(data['run']['logical_bytes'], 3)
            with self.assertRaises(ValueError):
                report([run / 'link'], base)

    def test_bad_candidate_preserves_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            seed = Path(tmp) / 'runtime.tar.gz'
            seed.write_bytes(bundle.ARCHIVE.read_bytes())
            before = seed.read_bytes()
            library = (patch('metrics_build.mac_library', return_value=b'fixture')
                       if sys.platform == 'linux' else contextlib.nullcontext())
            with library, patch.object(bundle, 'ARCHIVE', seed), \
                    patch('archive_bytes.encode', return_value=b'bad'):
                with self.assertRaises(tarfile.ReadError):
                    bundle.build(Path(__file__))
            self.assertEqual(before, seed.read_bytes())

    def test_archive(self):
        items={'z/b':(b'z',0o700),'a':(b'abc',0o600)}
        raw=encode(items)
        self.assertEqual(raw,encode(dict(reversed(list(items.items())))))
        self.assertEqual(raw[4:8],bytes(4))
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as tar:
            self.assertEqual(tar.getnames(),['a','z/b'])
            for name,(data,mode) in items.items():
                self.assertEqual(tar.extractfile(name).read(),data)
                self.assertEqual(tar.getmember(name).mode,mode)
    def test_size(self):
        rows=[('run',10,4096),('other',120,0),('run',10,4096)]
        self.assertEqual(summarize(iter(rows)),{'run':(2,20,8192),'other':(1,120,0)})
        self.assertEqual(summarize([]),{})
