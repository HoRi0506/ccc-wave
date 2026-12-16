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

    def test_partial_repeats_are_lossless_and_smaller(self):
        from unittest.mock import patch
        for question in ('문맥 확인 ' * 100, 'abc' * 150):
            tasks = [dict(files=[str(i)], question=q) for i, q in enumerate(
                (question, 'different', question, question))]
            data = dict(tasks=tasks, originals={}, files={}, checks='passed')
            before = digest(data)
            with patch('repeat_questions.compact', side_effect=lambda value: value):
                baseline = prompt_bytes('review', data, final_lane=3)
            encoded = prompt_bytes('review', data, final_lane=3)
            self.assertLess(len(encoded), len(baseline))
            body = json.loads(encoded)['input']
            self.assertEqual(body['question_definitions'], [question])
            for task in body['tasks']:
                if 'question_ref' in task:
                    task['question'] = body['question_definitions'][task.pop('question_ref')]
            self.assertEqual(body['tasks'], tasks)
            self.assertEqual(digest(data), before)

    def test_preexisting_ref_never_reinterpreted(self):
        tasks = [dict(files=['f'], question=q) for q in ('x'*300, 'b', 'x'*300)]
        tasks[0]['question_ref'] = 0
        data = dict(tasks=tasks, originals={}, files={}, checks='passed')
        encoded = prompt_bytes('review', data, final_lane=1)
        self.assertNotIn('question_definitions', json.loads(encoded)['input'])
