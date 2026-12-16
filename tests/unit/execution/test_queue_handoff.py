from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from addition_queue import store
from completion import persist
from handoff_order import matches
from plan import digest, load, save
from queue_handoff import eligible_queue, remember
from queue_lease import lease


class TransferTests(unittest.TestCase):
    def test_order(self):
        a,b = 'a'*64,'b'*64
        self.assertTrue(matches([a,b],[a,b]))
        self.assertTrue(matches([str(i)*64 for i in range(8)], [str(i)*64 for i in range(8)]))
        for sequence in ([],[a,a],['A'*64],['a'*63],[{}],['０'*64],(a,),None):
            self.assertFalse(matches(sequence,sequence))
        self.assertFalse(matches([a,b],[b,a]))

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        def snap(name):
            (self.root/name).touch()
            return dict(plan=dict(root=str(self.root),tasks=[dict(files=[name])]),
                        scope=dict(session='test'), images=[],roles=[],originals=digest({}))
        parent = snap('parent.py')
        self.head = digest(parent)
        save(self.root/'plan.json',parent)
        save(self.root/'reserved.json',self.head)
        save(self.root/'interrupted.json',dict(head=self.head))
        self.child = snap('child.py')
        self.key = digest(self.child)
        self.path = self.root/('.queue-'+self.key)
        self.guard = lease(self.root,self.key,self.head,[],False)
        self.addCleanup(self.guard.close)
        remember(self.root,self.key,self.child)
        store(self.root,0,[self.key])
        checker = patch('assigned_run.recheck', return_value=([],{}))
        self.check = checker.start()
        self.addCleanup(checker.stop)

    def test_frozen_waiter_and_source_drift(self):
        self.assertEqual(eligible_queue(self.root,self.head),[self.child])
        self.check.return_value = ([],{'changed':1})
        self.assertEqual(eligible_queue(self.root,self.head),[])
        (self.root/'interrupted.json').unlink()
        with self.assertRaises(ValueError):
            eligible_queue(self.root,self.head)

    def test_registration_change_or_prior_admission(self):
        self.guard.close()
        path = self.path/'registration.json'
        old = load(path)
        persist(path,dict(old,generation='c'*32))
        self.assertEqual(eligible_queue(self.root,self.head),[])
        persist(path,old)
        save(self.path/'admitted.json','addition-1')
        self.assertEqual(eligible_queue(self.root,self.head),[])
