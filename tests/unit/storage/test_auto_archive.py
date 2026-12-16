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
