import fcntl
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'wave'))
from test_run_archive import fixture
import storage_settings as config
from storage_preview import batch
from storage_policy import valid, summary


class StoragePreviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.path = self.root/'policy'
        change = patch.object(config, 'PATH', self.path)
        change.start()
        self.addCleanup(change.stop)

    def test_settings(self):
        self.assertEqual(config.configure([])['policy'], dict(days=30, limit_mib=512))
        self.assertFalse(self.path.exists())
        config.configure(['set','0','5'])
        for args in [['set','-1','5'], ['set','1','0'], ['set','0','02.5']]:
            with self.assertRaises(ValueError):
                config.configure(args)
        self.assertEqual(config.settings(), dict(days=0, limit_mib=5))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.path.write_text('{"days":0,"days":2,"limit_mib":5}')
        with self.assertRaises(ValueError):
            config.configure([])

    def test_symlink(self):
        self.path.symlink_to(self.root/'private')
        with self.assertRaises(OSError):
            config.configure(['set','0','1'])
        self.assertFalse((self.root/'private').exists())

    def test_mixed(self):
        a,b,c,d = [self.root/k for k in 'abcd']
        for path in (a,b,c,d):
            fixture(path)
        (b/'PIN').touch()
        self.assertEqual(batch([a])['items'][0]['state'], 'recent')
        config.configure(['set','0','1'])
        with (c/'.runner.lock').open() as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            result = batch([a,b,c,d,a])
        self.assertEqual([i['state'] for i in result['items']],
                         ['eligible','protected','busy','eligible','duplicate'])
        self.assertEqual(result['eligible']['count'], 2)
        self.assertNotIn(str(self.root), json.dumps(result))
        self.assertFalse(result['automatic_deletion'])
        self.assertFalse(result['over_limit'])
        for bad in ([], [a]*33):
            with self.assertRaises(ValueError):
                batch(bad)

    def test_limit_is_advisory(self):
        config.configure(['set','0','1'])
        run = self.root/'run'
        fixture(run)
        with patch('storage_preview.preview',return_value=dict(
                bytes=1048577, compressed_bytes=500, state='eligible')):
            result = batch([run])
        self.assertEqual(result['eligible']['over_bytes'], 1)
        self.assertTrue(result['over_limit'])
        self.assertTrue((run/'finished.json').is_file())


class Policy(unittest.TestCase):
    def test_values(self):
        for days,limit in [(0,1),(36500,1048576),(30,512)]:
            self.assertTrue(valid(dict(days=days,limit_mib=limit)))
        for days,limit in [(True,1),(1,False),(1.0,1),(-1,1),(36501,1),(30,0),(1,1048577)]:
            self.assertFalse(valid(dict(days=days,limit_mib=limit)))
        self.assertFalse(valid(dict(days=1,limit_mib=1,extra=True)))
        self.assertFalse(valid(None))
    def test_total(self):
        self.assertEqual(summary(iter([(100,10),(200,25)]),300),
                         dict(count=2,source_bytes=300,copy_bytes=35,over_bytes=0))
        self.assertEqual(summary([(101,201)],100)['over_bytes'],1)
        self.assertEqual(summary([],1)['count'],0)
