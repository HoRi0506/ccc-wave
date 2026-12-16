import json
import os
import unittest

from prompt_bytes import prompt_bytes
from stable_sources import experimental_packet


class SourceOrder(unittest.TestCase):
    def test_prefix_preserves_all_fields(self):
        sources = {'a.py':'one', 'b.py':'b'*5000, 'c.py':'c'*5000}
        body = dict(task=dict(files=['a.py']), sources=sources)
        first = experimental_packet(prompt_bytes('work', body))
        self.assertEqual(json.loads(first)['input'], body)
        self.assertEqual(list(sources), ['a.py','b.py','c.py'])
        sources['a.py'] = 'two'
        second = experimental_packet(prompt_bytes('work', body))
        self.assertGreater(len(os.path.commonprefix([first, second])), 10000)
        self.assertEqual(json.loads(second)['input'], body)

    def test_small_or_aliased(self):
        for size in (1, 5000):
            body = dict(task=dict(files=['a']), sources={'a':'x'*size,'b':'x'*size})
            payload = json.loads(experimental_packet(prompt_bytes('work', body)))['input']
            self.assertEqual(next(iter(payload['sources'])), 'a')
            if size > 1:
                self.assertEqual(payload['source_copy_of'], {'b':'a'})
