import json
import unittest

from prompt_bytes import prompt_bytes


class PeerReferences(unittest.TestCase):
    def test_lossless_without_mutating_receipt(self):
        data = dict(task={'files':['a.py','b.py']}, originals=dict.fromkeys(['a.py','b.py'],'가'*300),
                    candidate=dict(files=dict.fromkeys(['a.py','b.py'],'x'*300)))
        before = json.dumps(data)
        for provider in (None,'codex'):
            self.assertEqual(json.loads(prompt_bytes('review',data,review_provider=provider))['input'],data)
        body = json.loads(prompt_bytes('review',data,review_provider='claude'))['input']
        self.assertEqual(json.dumps(data),before)
        for field, files in [('original_copy_of',body['originals']),
                             ('candidate_copy_of',body['candidate']['files'])]:
            for name, original in body.pop(field).items():
                files[name] = files[original]
        self.assertEqual(body,data)

    def test_small_and_distinct_kept(self):
        data = dict(task={}, originals={'a':'x','b':'x'},
                    candidate=dict(files={'a':'x'*500,'b':'x'*500+' '}))
        self.assertEqual(json.loads(prompt_bytes('review',data,review_provider='claude'))['input'],data)
