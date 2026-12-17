import unittest
from types import SimpleNamespace
from unittest.mock import patch
import setup_viewer


class SessionLinks(unittest.TestCase):
    def test_same_server_distinct_aliases(self):
        base = 'http://127.0.0.1:49364/#'+'a'*64
        with patch('http.client.HTTPConnection') as http:
            reply = http.return_value.getresponse.return_value
            reply.status = 200
            reply.getheader.return_value = '1'
            for alias in ['1'*16, '2'*16]:
                presence = SimpleNamespace(current_alias=lambda _: alias)
                link, endpoint = setup_viewer._with_managed_alias((base, 'local'), presence)
                self.assertEqual(link, base+':'+alias)
                self.assertEqual(endpoint, 'local')
                http.return_value.request.assert_called_with('GET','/')
            reply.getheader.return_value = None
            self.assertEqual(setup_viewer._with_managed_alias((base,'local'),presence)[0],base)
            http.reset_mock()
            other=base.replace('127.0.0.1','example.org')
            self.assertEqual(setup_viewer._with_managed_alias((other,'local'),presence)[0],other)
            http.assert_not_called()
