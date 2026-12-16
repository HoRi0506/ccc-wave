import unittest
from recovery_policy import retryable, removable

class Policy(unittest.TestCase):
    def test_retry(self):
        self.assertIs(retryable('go',1,1,2),True)
        for args in [('go',1,0,2),('go',1,2,2),('ready',1,1,2),('go',True,1,2),('go',2,1,2),([],1,1,2)]:
            self.assertIs(retryable(*args),False)
    def test_remove(self):
        self.assertIs(removable('recoverable',False),True)
        for args in [('recoverable',0),('waiting',False),('recoverable',True),({},False)]:
            self.assertIs(removable(*args),False)
