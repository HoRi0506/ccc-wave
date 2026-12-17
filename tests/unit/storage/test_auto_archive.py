import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from auto_archive import after
from storage_settings import configure
from .test_run_archive import fixture


class AutoArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        policy = patch('storage_settings.PATH', self.base/'settings')
        policy.start()
        self.addCleanup(policy.stop)

    def finish(self, i, **params):
        folder = self.base/str(i)
        fixture(folder)
        for path in [*folder.rglob('*'), folder]:
            os.utime(path, (i+1, i+1))
        result = dict(state='verified', delivery='confirmed')
        result.update(params)
        after('finish-trusted', str(folder), result)
        return result

    def test_auto_copy_and_protection(self):
        self.assertNotIn('archive', self.finish(99))
        configure(['auto','on'])
        self.assertNotIn('archive', self.finish(98,delivery='pending'))
        self.assertNotIn('archive', self.finish(97,replayed=True))
        for i in range(32):
            self.assertEqual(self.finish(i)['archive']['state'], 'protected')
        self.assertEqual(self.finish(32)['archive']['states'], {'copied':1})
        self.assertEqual(len(list((self.base/'auto-archives').glob('*.gz'))), 1)
        self.assertTrue((self.base/'0/plan.json').exists())
        self.assertFalse(configure(['set','2','10'])['automatic_archive'])

    def test_bad_queue_does_not_fail_delivery(self):
        configure(['auto','on'])
        (self.base/'auto-queue.json').symlink_to(self.base/'settings')
        result = self.finish(1)
        self.assertEqual(result['state'], 'verified')
        self.assertEqual(result['archive']['state'], 'deferred')

    def test_queue_limit_drops_tracking_only(self):
        configure(['auto','on'])
        with patch('auto_archive.KEEP', 2), patch('auto_archive.MAX_PENDING', 3):
            for i in range(4):
                with patch('auto_archive.maintain', return_value=dict(
                        items=[dict(position=1,state='recent')], totals=dict(states={'recent':1}),
                        archive_bytes=77,limit_bytes=123)):
                    summary = self.finish(i)['archive']
        self.assertTrue(summary['dropped_from_queue'])
        self.assertEqual((summary['tracked'], summary['waiting']), (3,1))
        self.assertEqual((summary['archive_bytes'], summary['limit_bytes']), (77,123))
        self.assertTrue((self.base/'0'/'finished.json').is_file())
        self.assertNotIn(str(self.base), str(summary))

    def test_inventory_validates_every_file(self):
        from archive_batch import inventory
        dest = self.base/'archive'
        dest.mkdir(mode=0o700)
        for i in range(50):
            entry = dest/str(i)
            entry.write_bytes(b'123')
            entry.chmod(0o600)
        self.assertEqual(inventory(dest), 150)
        (dest/'unrelated').symlink_to(dest/'1')
        with self.assertRaises(ValueError):
            inventory(dest)

    def test_full_rotation_and_recent_protection(self):
        from archive_rotation import select
        records = {str(i):i for i in range(512)}
        seen = []
        for _ in range(120):
            selected = select(records,32,4)
            seen.extend(selected)
            for name in selected:
                records[name] = records.pop(name)
        self.assertEqual(seen, [str(i) for i in range(480)])
        self.assertEqual(select(dict(a=2,b=2),1,1),['a'])
        self.assertEqual(select(dict(b=3,a=1),0,1),['b'])
        self.assertEqual(select(records,32,0),[])
