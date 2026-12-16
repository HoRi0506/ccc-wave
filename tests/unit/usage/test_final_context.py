import json
import unittest

from prompt_bytes import prompt_bytes
from plan import digest


class FinalContext(unittest.TestCase):
    def test_merged_review(self):
        data = dict(tasks=[dict(files=[k]) for k in ('a', 'b')],
                    originals=dict(a='가'*256, b='가'*256, c='가'*255),
                    files=dict(a='one', b='two'), checks='passed')
        before = digest(data)
        for lane, path in enumerate(('a','b'), 1):
            prompt = json.loads(prompt_bytes('review', data, final_lane=lane))
            body = prompt['input']
            self.assertEqual(body['review_scope'],dict(lane=lane, task_count=2, files=[path]))
            self.assertEqual(body['files'], data['files'])
            self.assertEqual(body['original_copy_of'], {'b':'a'})
            self.assertIn('original_copy_of', prompt['contract'])
            for name, ref in body['original_copy_of'].items():
                body['originals'][name] = body['originals'][ref]
            self.assertEqual(body['originals'], data['originals'])
        self.assertEqual(digest(data), before)
        self.assertEqual(json.loads(prompt_bytes('review', data))['input'], data)
        for invalid in (True, 0, 3):
            with self.assertRaises(ValueError):
                prompt_bytes('review', data, final_lane=invalid)

    def test_alias_must_save_bytes(self):
        data = dict(tasks=[dict(files=['a'])], originals={'A'*240:'x'*256,'b':'x'*256},
                    files={},checks='passed')
        body = json.loads(prompt_bytes('review', data, final_lane=1))['input']
        self.assertNotIn('original_copy_of', body)
        self.assertEqual(body['originals'], data['originals'])
