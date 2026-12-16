import tempfile
import unittest
from pathlib import Path

from approval_policy import review_input, stages
from assigned_run import approved
from plan import digest, save, selection


class Approval(unittest.TestCase):
    def setUp(self):
        self.snap = dict(execution_order=True, review_once=True,
                         plan=dict(mode='code',tasks=[dict(files=['file.py'])]),
                         roles=[[selection('codex',False),selection('claude',True)]])
        self.head = digest(self.snap)
        self.role = selection('claude', True)
        self.data = review_input(self.snap,self.head)
        self.item = dict(role=self.role, ordinal=1, request=digest(self.data),
                         session='a'*64,reply=dict(verdict='pass',findings=[]))

    def test_older_plans_keep_their_receipt_contract(self):
        self.assertEqual(stages(self.snap), ('odyssey',))
        self.assertIs(self.data['plan']['repair'],False)
        self.assertEqual(self.data['max_calls'],4)
        self.assertEqual(self.head,digest(self.snap))
        del self.snap['review_once']
        self.assertEqual(stages(self.snap), ('odyssey','confirm'))
        legacy = review_input(self.snap,digest(self.snap))
        self.assertNotIn('repair',legacy['plan'])
        self.assertEqual(legacy['max_calls'],5)

    def test_direct_receipt_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/'sessions').mkdir()
            save(folder/'sessions'/self.item['session'],dict(stage='odyssey',lane=0))
            path=folder/'odyssey-0.json'
            for diff in (dict(ordinal=True),dict(request='0'*64),dict(role={}),
                         dict(reply=dict(verdict='revise',findings=[])),dict(session='b'*64)):
                save(path,dict(self.item,**diff))
                with self.assertRaises((ValueError,OSError)):
                    approved(folder,self.snap,self.head)
                path.unlink()
            save(path,self.item)
            approved(folder,self.snap,self.head)
            save(folder/'confirm-0.json',{})
            with self.assertRaises(ValueError):
                approved(folder,self.snap,self.head)
