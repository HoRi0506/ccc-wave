import fcntl
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from archive_batch import maintain
from archive_fit import choose
from cache_writes import write_total
from rss_tree import tree_rss
from run_resources import _provider_written, report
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

    def _assert_written(self, providers, writes, index, expected, native=None):
        original = deepcopy((providers, writes))
        samples = [dict(input=row[index][0], cached=row[index][1],
                        cache_write=w[index] if type(w) is list and len(w) == 2 else None)
                   for row, w in zip(providers, writes) if row[index] is not None]
        self.assertEqual(write_total(samples), expected)
        chunks = [samples[start:start + 256] for start in range(0, len(samples), 256)]
        partials = [write_total(chunk) for chunk in chunks]
        seen = 0

        def bounded(chunk):
            nonlocal seen
            self.assertIs(type(chunk), list)
            self.assertGreater(len(chunk), 0)
            self.assertLessEqual(len(chunk), 256)
            self.assertEqual(chunk, chunks[seen])
            part = partials[seen]
            seen += 1
            return part

        with patch('cache_writes.write_total', side_effect=bounded), \
                patch.dict('sys.modules', {'native_metrics': native}):
            self.assertEqual(_provider_written(providers, writes, index), expected)
        self.assertEqual((providers, writes), original)
        if expected is not None:
            self.assertEqual(seen, len(chunks))
        elif not samples:
            self.assertEqual(seen, 0)

    def test_provider_written_chunk_sizes(self):
        for n in (0, 256, 257, 513):
            providers = [row for _ in range(n)
                         for row in ([[100,40,0], None], [None, [100,40,0]])]
            writes = [[2,3] for _ in providers]
            for index in (0, 1):
                with self.subTest(n=n, index=index):
                    native = SimpleNamespace(call=Mock(
                        side_effect=lambda name, prev, part: prev + part))
                    self._assert_written(providers, writes, index,
                                         n * (index + 2) if n else None, native)
                    self.assertEqual(native.call.call_count, max(0, (n + 255) // 256 - 1))
                    for args in native.call.call_args_list:
                        self.assertEqual(args.args[0], 'ccc_merge_count')

    def test_provider_written_missing_last_chunk(self):
        for n in (256, 257, 513):
            providers = [[[100,40,0], [100,40,0]] for _ in range(n)]
            for missing in (None, [0], (0, 0), [None, None]):
                writes = [[0,0] for _ in providers]
                writes[-1] = missing
                for index in (0, 1):
                    with self.subTest(n=n, missing=missing, index=index):
                        self._assert_written(providers, writes, index, None)

    def test_provider_written_zero_and_optional_export(self):
        providers = [[[100,40,0], [100,40,0]] for _ in range(513)]
        writes = [[0,0] for _ in providers]
        options = [None, SimpleNamespace(),
                   SimpleNamespace(call=Mock(side_effect=AttributeError('missing export'))),
                   SimpleNamespace(call=Mock(side_effect=RuntimeError('unavailable')))]
        options.extend(SimpleNamespace(call=Mock(return_value=value))
                       for value in (None, True, 'invalid', -2))
        for native in options:
            for index in (0, 1):
                with self.subTest(native=native, index=index):
                    self._assert_written(providers, writes, index, 0, native)
                    self._assert_written(providers, [[2,3] for _ in providers], index,
                                         513 * (index + 2), native)

    def test_provider_written_limit_and_overflow(self):
        limit = 10**12
        providers = [[[limit,0,0], [limit,0,0]] for _ in range(257)]
        writes = [[0,0] for _ in providers]
        writes[0] = [limit, limit]
        for index in (0, 1):
            self._assert_written(providers, writes, index, limit)
        writes[-1] = [1,1]
        for native in (None, SimpleNamespace(call=Mock(return_value=-1))):
            for index in (0, 1):
                with self.subTest(native=native, index=index):
                    self._assert_written(providers, writes, index, None, native)
        writes[1] = [1,1]
        for index in (0, 1):
            self._assert_written(providers, writes, index, None)

    def test_provider_written_zip_and_provider_separation(self):
        providers = [[[100,40,0], None], [None, [100,40,0]],
                     [[100,40,0], [100,40,0]]]
        self._assert_written(providers, [[0,None], [None,3]], 0, 0)
        self._assert_written(providers, [[0,None], [None,3]], 1, 3)
        self._assert_written(providers[:2], [[0,None], [None,3], None], 0, 0)
        self._assert_written([[None, [100,40,0]]], [None], 0, None)
        self._assert_written(providers, [[0,None], [None,3], [None,0]], 0, None)
        self._assert_written(providers, [[0,None], [None,3], [None,0]], 1, 3)
