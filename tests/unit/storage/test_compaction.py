import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from archive_batch import maintain
from run_archive import restore
from storage_settings import configure
from .test_run_archive import fixture


class SelectedCompaction(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.run = self.home/'run'
        self.dest = self.home/'copies'
        self.dest.mkdir(mode=0o700)
        fixture(self.run)
        self.source = self.run/'checks.json'
        self.data = json.dumps(dict(state='verified', values=['example']*2000)).encode()
        self.source.write_bytes(self.data)
        policy = patch('storage_settings.PATH', self.home/'settings')
        policy.start()
        self.addCleanup(policy.stop)
        self.age()

    def age(self):
        for path in [*self.run.rglob('*'), self.run]:
            os.utime(path, (1, 1))

    def compact(self):
        return maintain(self.dest, [self.run], compact=True)

    def test_opt_in_and_recovery(self):
        self.assertFalse(configure([])['compact_selected'])
        with self.assertRaises(ValueError):
            self.compact()
        self.assertFalse(list(self.dest.iterdir()))
        configure(['compact', 'on'])
        result = self.compact()
        self.assertEqual(result['items'][0]['compaction'], 'complete')
        self.assertFalse(self.source.exists())
        self.assertGreater(result['totals']['net_reduction_bytes'], 0)
        receipt = json.loads((self.run/'compacted.json').read_text())
        restore(Path(receipt['archive']), receipt['sha256'], self.home/'out')
        self.assertEqual((self.home/'out/checks.json.record').read_bytes(), self.data)
        self.assertEqual(self.compact()['items'][0]['state'], 'protected')

    def test_age_reset_and_disable(self):
        configure(['compact','on'])
        self.source.touch()
        self.assertEqual(self.compact()['items'][0]['state'], 'recent')
        self.assertFalse(configure(['set','0','1'])['compact_selected'])
        with self.assertRaises(ValueError):
            configure(['compact','on'])
        configure(['set','1','1'])
        configure(['compact','on'])
        self.assertFalse(configure(['compact','off'])['compact_selected'])

    def test_backup_only_and_corruption(self):
        configure(['compact','on'])
        maintain(self.dest, [self.run])
        self.assertTrue(self.source.exists())
        next(self.dest.iterdir()).write_bytes(b'damaged')
        self.assertEqual(self.compact()['items'][0]['state'], 'unverified')
        self.assertEqual(self.source.read_bytes(), self.data)

    def test_restore_failure_and_pin(self):
        configure(['compact','on'])
        with patch('archive_compact.restore', side_effect=OSError()):
            self.assertEqual(self.compact()['items'][0]['compaction'], 'held')
        (self.run/'PIN').touch()
        self.assertEqual(self.compact()['items'][0]['state'], 'protected')
        self.assertEqual(self.source.read_bytes(), self.data)

    def test_new_pin_during_restore_keeps_originals(self):
        configure(['compact','on'])
        def pin(*args):
            result = restore(*args)
            (self.run/'PIN').touch()
            return result
        with patch('archive_compact.restore', side_effect=pin):
            self.assertEqual(self.compact()['items'][0]['compaction'], 'held')
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertFalse((self.run/'compacted.json').exists())

    def test_interrupted_removal_preserves_recovery_pointer(self):
        configure(['compact','on'])
        unlink = Path.unlink
        def fail(path, *args, **kwargs):
            if path == self.source:
                raise OSError('interrupted')
            return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', fail):
            self.assertEqual(self.compact()['items'][0]['compaction'], 'incomplete')
        receipt = json.loads((self.run/'compacted.json').read_text())
        restore(Path(receipt['archive']), receipt['sha256'], self.home/'out')
        self.assertEqual((self.home/'out/checks.json.record').read_bytes(), self.data)
        self.assertEqual(self.compact()['items'][0]['state'], 'protected')

    def test_no_deletion_when_receipt_exceeds_savings(self):
        configure(['compact','on'])
        with patch('archive_compact.json') as encoder:
            encoder.dumps.return_value = 'x'*100000
            report = self.compact()
        self.assertEqual(report['items'][0]['compaction'], 'held')
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertFalse((self.run/'compacted.json').exists())
