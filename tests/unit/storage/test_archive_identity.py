import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from archive_batch import maintain
from run_archive import restore
from .test_run_archive import fixture


class BatchIntegrity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.dest = self.home/'archive'
        self.dest.mkdir(mode=0o700)
        self.first = self.home/'first'
        fixture(self.first)
        policy = patch('storage_preview.settings', return_value=dict(days=0, limit_mib=1))
        policy.start()
        self.addCleanup(policy.stop)
        self.created = maintain(self.dest, [self.first])['items'][0]
        self.path = self.dest/(self.created['snapshot']+'.gz')

    def test_matching_archive_can_be_restored_without_a_second_copy(self):
        batch = maintain(self.dest, [self.first, self.first])
        row = batch['items'][0]
        self.assertEqual(row['sha256'], self.created['sha256'])
        self.assertEqual(batch['totals'], dict(states=dict(exists=1, duplicate=1),
            source_bytes=0, added_bytes=0, existing_bytes=self.path.stat().st_size,
            reclaimed_bytes=0))
        result = restore(self.path, row['sha256'], self.home/'restored')
        self.assertEqual(result['snapshot'], row['snapshot'])

    def test_corrupt_copy_does_not_block_next_run(self):
        other = self.home/'other'
        fixture(other)
        (other/'checks.json').write_text(json.dumps(dict(state='verified', name='other')))
        damaged = self.path.read_bytes()[:-5]
        self.path.write_bytes(damaged)
        report = maintain(self.dest, [self.first, other])
        self.assertEqual(report['totals']['states'], dict(unverified=1, copied=1))
        self.assertEqual(self.path.read_bytes(), damaged)
        self.assertEqual(report['totals']['added_bytes'] + len(damaged), report['archive_bytes'])
        self.assertNotIn('sha256', report['items'][0])

    def test_valid_but_different_snapshot_is_not_a_match(self):
        other = self.home/'other'
        fixture(other)
        (other/'checks.json').write_text('{"state":"verified","other":true}')
        row = maintain(self.dest, [other])['items'][0]
        payload = (self.dest/(row['snapshot']+'.gz')).read_bytes()
        self.path.write_bytes(payload)
        report = maintain(self.dest, [self.first])
        self.assertEqual(report['totals']['states'], dict(unverified=1))
        self.assertEqual(report['totals']['existing_bytes'], 0)
        self.assertEqual(self.path.read_bytes(), payload)
