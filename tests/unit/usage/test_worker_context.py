import json
import unittest
from prompt_bytes import prompt_bytes


class WorkerContext(unittest.TestCase):
    def test_scope_is_kept_in_host_not_sent_as_worker_content(self):
        for provider in ['codex', 'claude']:
            body = dict(task=dict(files=['a']), sources={'a':'edit', 'z':'z'*5000},
                        assignment=dict(sha256='x', role_id='worker',
                                        context=dict(scope_key='y', done='check')))
            def encode():
                return prompt_bytes('work', body, worker_provider=provider)
            first = encode()
            self.assertEqual(body['assignment']['sha256'], 'x')
            self.assertEqual(body['assignment']['context']['scope_key'], 'y')
            body['assignment']['sha256'] = 'next'
            body['assignment']['context']['scope_key'] = 'next'
            self.assertEqual(first, encode())
            visible = json.loads(first)['input']
            self.assertEqual(visible['assignment'], dict(role_id='worker', context=dict(done='check')))
            self.assertEqual(list(visible['sources']), ['z', 'a'])
            self.assertEqual(visible['sources'], body['sources'])
            self.assertEqual(json.loads(prompt_bytes('review', body))['input'], body)
            body['sources']['a'] = 'changed'
            self.assertNotEqual(first, encode())

    def test_stable_order_does_not_break_aliases(self):
        body = dict(task=dict(files=['a']), sources={'a':'x'*5000, 'b':'x'*5000})
        reduced = json.loads(prompt_bytes('work', body, worker_provider='claude'))['input']
        self.assertEqual(reduced['source_copy_of'], {'b':'a'})
