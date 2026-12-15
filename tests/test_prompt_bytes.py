import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'wave'))
from prompt_bytes import prompt_bytes
from plan import encode, digest


class PromptTests(unittest.TestCase):
    def test_retry_prefix_and_integrity(self):
        data = dict(task={'question': '수정'}, originals={'a.py': 'x = 1\n' * 100},
                    assignment=dict(context={'id':'a'}, instructions='rules', role_id='worker'),
                    candidate={'files': {'a.py': 'one'}})
        revised = dict(data, candidate={'files': {'a.py': 'two'}})
        old = lambda obj: encode(dict(input=obj, contract='review'))
        new = lambda obj: prompt_bytes('review', obj)
        before = digest(data)
        for item in (data, revised):
            self.assertEqual(json.loads(old(item)), json.loads(new(item)))
            self.assertLess(len(new(item)), len(old(item)))
        prefix = lambda fn: len(os.path.commonprefix([fn(data), fn(revised)]))
        self.assertGreater(prefix(new), prefix(old))
        self.assertEqual(before, digest(data))

    def test_role_before_retry_and_review_data(self):
        data = dict(assignment=dict(instructions='fixed', role_id='reviewer',
                                    context=dict(retry='changed', execution='stable')),
                    task=dict(reviewed_inputs={'a':1}, question='question'))
        raw = prompt_bytes('contract', data)
        self.assertEqual(json.loads(raw)['input'], data)
        self.assertLess(raw.index(b'fixed'), raw.index(b'stable'))
        self.assertLess(raw.index(b'stable'), raw.index(b'changed'))
        self.assertLess(raw.index(b'question'), raw.index(b'reviewed_inputs'))

    def test_reject_nan(self):
        with self.assertRaises(ValueError):
            prompt_bytes('check', {'metric':float('nan')})

    def test_saved_plan_and_in_memory_review_are_byte_identical(self):
        data = dict(plan=dict(tasks=[dict(size='small', files=['a.py'], done='OK')]),
                    roles=[[dict(provider='claude', model='opus', effort='high')]],
                    assignment=dict(context=dict(policy=dict(small='claude',large='codex'))))
        persisted = json.loads(encode(data))
        self.assertEqual(prompt_bytes('plan', data), prompt_bytes('plan', persisted))
        data['plan']['tasks'][0]['files'].append('b.py')
        self.assertNotEqual(prompt_bytes('plan', data), prompt_bytes('plan', persisted))

    def test_final_review_shared_tree_precedes_lane_metadata(self):
        data = dict(originals={'a': 'x'*2000}, tasks=[{'id':'a'}, {'id':'b'}],
                    checks='passed', files={'a':'y'*2000})
        jobs = [dict(data,assignment=dict(context={'id':k})) for k in ('a','b')]
        payloads = [prompt_bytes('review', job) for job in jobs]
        self.assertNotEqual(*payloads)
        self.assertGreater(len(os.path.commonprefix(payloads)),4000)
        for job, raw in zip(jobs, payloads):
            self.assertEqual(json.loads(raw)['input'],job)
