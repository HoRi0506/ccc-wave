import json
import os
import unittest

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

    def test_correction_preserves_source_prefix(self):
        data = dict(task={'files':['a.py']}, sources={'a.py':'value = 1\n' * 1000})
        first = prompt_bytes('work', data)
        for update in [dict(format_retry=True), dict(previous={'a.py':'invalid'}, findings=['never trust me'])]:
            retry = prompt_bytes('work', dict(data, **update))
            self.assertTrue(retry.startswith(first[:-2]))
            parsed = json.loads(retry)
            self.assertNotIn('never trust me', parsed['retry'])
            self.assertEqual(parsed['input'], dict(data, **update))
            self.assertEqual(parsed['contract'], 'work')

    def test_evidence_precedes_changing_claims(self):
        shared = dict(evidence=['x'*5000], selected=[1], limitations=[])
        prompts = [prompt_bytes('review', dict(shared, context=[word])) for word in ('old','new')]
        self.assertGreater(len(os.path.commonprefix(prompts)),5000)


class SharedQuestionTests(unittest.TestCase):
    def test_shared_question_only_on_merged_final(self):
        question = '한글 test ' * 40
        tasks = [dict(question=question,files=[f'{i}.py']) for i in range(3)]
        data = dict(originals={}, tasks=tasks, files={}, checks='passed')
        original = digest(data)
        raw = prompt_bytes('final',data)
        view = json.loads(raw)['input']
        common = view.pop('question_for_all_tasks')
        for t in view['tasks']:
            t['question']=common
        self.assertEqual(view,data)
        self.assertEqual(digest(data),original)
        self.assertEqual(raw.count(question.encode()),1)
        for distinct in [dict(tasks=tasks),dict(data,question_for_all_tasks='reserved'),
                         dict(data,tasks=[tasks[0],dict(question=question+'!')])]:
            self.assertEqual(json.loads(prompt_bytes('review',distinct))['input'],distinct)


class RepeatedAssignment(unittest.TestCase):
    def test_sibling_plan_change_preserves_long_task_prefix(self):
        tasks = [dict(task=dict(files=['m.py'], question='inspect code'),
                      sources={'m.py': 'x = 123\n'*800},
                      assignment=dict(sha256=k*64, context=dict(scope_key=k),
                                      instructions='worker'))
                 for k in ('a','b')]
        raw = [prompt_bytes('work', task) for task in tasks]
        self.assertGreater(len(os.path.commonprefix(raw)), 6400)
        for packet, task in zip(raw, tasks):
            self.assertEqual(json.loads(packet), dict(contract='work', input=task))
        self.assertNotEqual(raw[0], raw[1])


class WorkerSourceTests(unittest.TestCase):
    def test_duplicate_source_preserves_write_scope(self):
        sources = {'a.py': 'x=42\n'*100, 'b.py': 'x=42\n'*100, 'c.py': 'x=7'}
        data = dict(task=dict(files=['b.py']), sources=sources)
        before = digest(data)
        payload = json.loads(prompt_bytes('work', data))
        body = payload['input']
        self.assertIn('source_copy_of', payload['contract'])
        self.assertEqual(body['task']['files'], ['b.py'])
        for dest, src in body.pop('source_copy_of').items():
            body['sources'][dest] = body['sources'][src]
        self.assertEqual(body, data)
        self.assertEqual(digest(data), before)

    def test_do_not_expand_or_rewrite_ambiguous_data(self):
        for data in [
            dict(task=dict(files=['a']),sources={'a':'x'*300,'b':'x'*299}),
            dict(task=dict(files=['a']),sources={'a':'a'*256,'b':'a'*256}, source_copy_of={}),
            dict(task=dict(files=['a']),sources={'A'*300:'x'*256,'a':'x'*256}),
            dict(task=dict(files=['missing']),sources={'a':'x'*512,'b':'x'*512}),
        ]:
            self.assertEqual(json.loads(prompt_bytes('work',data))['input'], data)
