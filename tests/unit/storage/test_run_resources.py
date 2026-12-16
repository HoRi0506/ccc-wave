import fcntl
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from archive_batch import maintain
from archive_fit import choose
from rss_tree import tree_rss
from run_resources import report
from .test_run_archive import fixture


class LocalPolicy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.run = self.root/'run'
        self.dest = self.root/'copies'
        self.dest.mkdir(mode=0o700)
        fixture(self.run)
        policy = patch('storage_preview.settings', return_value=dict(days=0, limit_mib=1))
        policy.start()
        self.addCleanup(policy.stop)

    def test_active_and_pinned(self):
        second = self.root/'other'
        fixture(second)
        (second/'PIN').touch()
        with (self.run/'.runner.lock').open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            rows = maintain(self.dest, [self.run, second])['items']
        self.assertEqual([row['state'] for row in rows], ['busy','protected'])
        self.assertFalse(list(self.dest.iterdir()))

    def test_quota_and_idempotence(self):
        original = (self.run/'frame.json').read_bytes()
        full = self.dest/'existing'
        with full.open('xb') as stream:
            stream.truncate(1024**2)
        full.chmod(0o600)
        self.assertEqual(maintain(self.dest, [self.run])['items'][0]['state'], 'over_limit')
        full.unlink()
        rows = maintain(self.dest, [self.run,self.run])['items']
        self.assertEqual([row['state'] for row in rows], ['copied','duplicate'])
        self.assertEqual(maintain(self.dest,[self.run])['items'][0]['state'], 'exists')
        self.assertEqual((self.run/'frame.json').read_bytes(), original)
        self.assertEqual(len(list(self.dest.iterdir())), 1)

    def test_separate_folder(self):
        with self.assertRaises(ValueError):
            maintain(self.run, [self.run])

    def test_skip_large_and_duplicate(self):
        self.assertEqual(choose([('a',9),('a',1),('b',4),('c',2)],6), [2,3])

    def test_tree(self):
        self.assertEqual(tree_rss([(4,2,7),(2,1,3),(1,0,1),(3,1,9)],2), 10240)
        self.assertEqual(tree_rss([(2,3,0),(3,2,2)],2), 2048)
        self.assertIsNone(tree_rss([],7))

    def test_legacy_unknown_and_rollup(self):
        self.assertIsNone(report(self.run)['sampled_max_tree_rss_bytes'])
        child = self.run/'addition-1'
        fixture(child)
        for run in [self.run, child]:
            (run/'frame.json').write_text(json.dumps(dict(pulse=dict(
                usage=[100,10,60], rss_sample=[10240,2]))))
        stats = report(self.run)
        self.assertEqual(stats['samples'], 4)
        self.assertEqual(stats['tokens'], dict(input=200,output=20,cached=120,hit=60))
        self.assertEqual(stats['sampled_max_tree_rss_bytes'], 10240)

    def test_write_total_including_legacy(self):
        child = self.run/'addition-1'
        fixture(child)
        pulse = dict(provider_cache=[None,[100,40,0]],provider_writes=[None,60],rss_sample=[4096,7])
        for run in (self.run,child):
            (run/'frame.json').write_text(json.dumps(dict(pulse=pulse)))
        self.assertEqual(report(self.run)['samples'],14)
        self.assertEqual(report(self.run)['provider_cache']['claude']['written'],120)
        del pulse['provider_writes']
        (child/'frame.json').write_text(json.dumps(dict(pulse=pulse)))
        self.assertIsNone(report(self.run)['provider_cache']['claude']['written'])
