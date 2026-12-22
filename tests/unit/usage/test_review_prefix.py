"""Peer reviews keep read-only originals in a stable prefix."""
import copy
import json
import os
import unittest
from unittest import mock

from prompt_bytes import prompt_bytes
from stable_context import review_input

PROVIDERS = ('codex', 'claude')
CONTRACT = 'Review the candidate.'


def packet(writable='x = 1\n', lines=300):
    return {
        'assignment': {'instructions': 'check', 'role_id': 'reviewer', 'sha256': 'f' * 64},
        'task': {'id': 'one', 'question': 'Change a.py', 'files': ['a.py']},
        'originals': {
            'a.py': writable,
            'b.py': ''.join('b%d = %d\n' % (i, i) for i in range(lines)),
            'c.py': ''.join('c%d = %d\n' % (i, i + 7) for i in range(lines)),
        },
        'candidate': {'files': {'a.py': 'z = 3\n'}},
        'plan_digest': 'e' * 64,
    }


def unarranged(data, **options):
    with mock.patch('stable_context.review_input', side_effect=lambda body, size: body):
        return prompt_bytes(CONTRACT, data, **options)


def common(left, right):
    return len(os.path.commonprefix([left, right]))


def no_size(_):
    raise AssertionError('size must not run')


class ReviewPrefixTest(unittest.TestCase):
    def test_same_json_with_writable_last(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                data = packet()
                before = json.dumps(data)
                result = prompt_bytes(CONTRACT, data, review_provider=provider)
                decoded = json.loads(result)
                self.assertEqual(decoded, json.loads(unarranged(data, review_provider=provider)))
                self.assertEqual(list(decoded)[0], 'contract')
                self.assertEqual(list(decoded['input']['originals']), ['b.py', 'c.py', 'a.py'])
                self.assertEqual(decoded['input']['assignment']['sha256'], 'f' * 64)
                self.assertEqual(json.dumps(data), before)

    def test_changed_writable_keeps_longer_prefix(self):
        first, second = packet(), packet('y = 2\n')
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                old = common(unarranged(first, review_provider=provider),
                             unarranged(second, review_provider=provider))
                new = common(prompt_bytes(CONTRACT, first, review_provider=provider),
                             prompt_bytes(CONTRACT, second, review_provider=provider))
                self.assertGreater(new, old + 4096)

    def test_small_input_is_unchanged(self):
        data = packet(lines=2)
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                self.assertEqual(prompt_bytes(CONTRACT, data, review_provider=provider),
                                 unarranged(data, review_provider=provider))

    def test_other_calls_skip_helper(self):
        calls = [{}, {'worker_provider': 'codex'}, {'worker_provider': 'claude'}]
        calls += [{'review_provider': p, 'final_lane': 0} for p in PROVIDERS]
        for options in calls:
            with self.subTest(options=options):
                with mock.patch('stable_context.review_input') as helper:
                    prompt_bytes(CONTRACT, packet(), **options)
                helper.assert_not_called()

    def test_size_boundary_and_no_mutation(self):
        body = packet()
        before = json.dumps(body)
        self.assertIs(review_input(body, lambda _: 4095), body)
        result = review_input(body, lambda _: 4096)
        self.assertEqual(result, body)
        self.assertEqual(list(result), list(body))
        self.assertEqual(list(result['originals']), ['b.py', 'c.py', 'a.py'])
        self.assertEqual(json.dumps(body), before)

    def test_unsupported_shapes_return_same_body(self):
        large = 'x' * 5000
        changes = {
            'alias': {'original_copy_of': {'d.py': 'b.py'}},
            'tasks': {'tasks': []},
            'originals list': {'originals': []},
            'int value': {'originals': {'a.py': 5, 'b.py': large}},
            'mixed names': {'originals': {'a.py': large, 1: 'one'}},
            'task text': {'task': 'a.py'},
            'files missing': {'task': {}},
            'files text': {'task': {'files': 'a.py'}},
            'files nonstring': {'task': {'files': ['a.py', 1]}},
            'files unhashable': {'task': {'files': [['a.py']]}},
        }
        for name, change in changes.items():
            with self.subTest(name=name):
                body = dict(packet(), **change)
                before = copy.deepcopy(body)
                self.assertIs(review_input(body, no_size), body)
                self.assertEqual(body, before)
        body = packet()
        del body['candidate']
        self.assertIs(review_input(body, no_size), body)
        self.assertIsNone(review_input(None, no_size))

    def test_invalid_file_lists_keep_order(self):
        for files in ([], ['a.py', 'a.py'], ['missing.py']):
            with self.subTest(files=files):
                body = dict(packet(), task={'files': files})
                result = review_input(body, lambda _: 4096)
                self.assertEqual(json.dumps(result), json.dumps(body))


if __name__ == '__main__':
    unittest.main()
