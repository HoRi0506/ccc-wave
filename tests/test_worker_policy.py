import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
import worker_policy as policy
from assigned_run import packet


class WorkerPolicyTests(unittest.TestCase):
    def test_limits(self):
        for changes in ({'small':'auto'},{'extra':True},{'availability':{}},
                        {'allow_fallback':1},{'claude':None}):
            with self.assertRaises(ValueError):
                policy.validate({**policy.defaults(),**changes})
        for key,value in [('model','other'),('provider','claude'),('effort','xhigh')]:
            data = policy.defaults()
            data['codex'][key] = value
            with self.assertRaises(ValueError):
                policy.validate(data)

    def test_modified_settings_block_next_call(self):
        record = dict(draft=dict(table=dict(policy=policy.defaults())))
        with patch.object(policy,'read',return_value={}),self.assertRaisesRegex(ValueError,'replan'):
            packet(record,'work',1,{},{})

    def test_no_permission_or_no_verified_backup(self):
        data = policy.defaults()
        choices = [dict(worker=dict(provider=p)) for p in ('claude','codex')]
        data['availability']['claude']='unavailable'
        with self.assertRaises(ValueError):
            policy.select_rank(data,choices)
        data['allow_fallback']=True
        with self.assertRaises(ValueError):
            policy.select_rank(data,choices)
        data['availability']['codex']='ready'
        self.assertEqual(policy.select_rank(data,choices),2)
