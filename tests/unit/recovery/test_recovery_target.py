import unittest
from recovery_target import match_target


class Target(unittest.TestCase):
    def test_must_be_unique_current_and_held(self):
        token = '0123456789abcdef:1'
        a = dict(token=token,state='interrupted')
        b = dict(token=token+'2',state='interrupted')
        self.assertEqual(match_target([b,a],token),1)
        for extra in [dict(state='unknown'),a,dict(a,state='active')]:
            self.assertIsNone(match_target([extra,a],token))
        self.assertIsNone(match_target([dict(a,state='active')],token))
        for code in [token+'0',token[:-1]+'01',token[:-1]+'256',token.upper(),None]:
            self.assertIsNone(match_target([a],code))
