"""Small single reviews keep reusable input ahead of assignment and retry evidence."""
import copy
import json
import os
import unittest
from unittest import mock

from prompt_bytes import _size, prompt_bytes
from transport_order import small_review_order

PROVIDERS = ('codex', 'claude')
CONTRACT = 'Review the candidate.'


def review():
    return {
        'assignment': {'instructions': '독립 검수자는 근거를 확인한다.',
                       'role_id': 'reviewer', 'sha256': 'a' * 64},
        'verification': '단위 테스트 통과',
        'roles': ['검수자', 'worker'],
        'originals': {'a.py': 'label = "이전 값 🙂"'},
        'task': {'files': ['a.py'], 'question': '라벨을 새 값으로 바꾼다.'},
        'candidate': {'a.py': 'label = "새 값 하나"'},
    }


def retry_review():
    return dict(review(), plan_digest='d' * 64, test_report='실패 1건',
                findings=['b', 'a'], previous={'a.py': 'old'}, files={'a.py': 'x'},
                retry=1, format_retry=False, zeta='z', alpha='a')


def encode(data, provider, **kwargs):
    return prompt_bytes(CONTRACT, data, review_provider=provider, **kwargs)


def encode_old(data, provider, **kwargs):
    with mock.patch('transport_order.small_review_order',
                    side_effect=lambda body, *args, **kw: body):
        return encode(data, provider, **kwargs)


def shared(left, right):
    return len(os.path.commonprefix([left, right]))


def order(body, provider='codex', **kwargs):
    kwargs.setdefault('originals', body.get('originals'))
    return small_review_order(body, _size, review_provider=provider, **kwargs)


class RetryOrderTest(unittest.TestCase):
    def test_same_assignment_keeps_at_least_the_old_prefix(self):
        first, second = review(), review()
        second['candidate'] = {'a.py': 'label = "다른 값 둘"'}
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                new = shared(encode(first, provider), encode(second, provider))
                old = shared(encode_old(first, provider), encode_old(second, provider))
                self.assertGreaterEqual(new, old)
                self.assertGreater(new, encode(first, provider).index(b'"candidate":'))

    def test_changed_assignment_hash_extends_the_prefix(self):
        first, second = review(), review()
        second['candidate'] = {'a.py': 'label = "다른 값 둘"'}
        second['assignment']['sha256'] = 'b' * 64
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                new = shared(encode(first, provider), encode(second, provider))
                old = shared(encode_old(first, provider), encode_old(second, provider))
                self.assertGreater(new, old)

    def test_changed_retry_flag_follows_common_context(self):
        first, second = retry_review(), retry_review()
        second['format_retry'] = True
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                left, right = encode(first, provider), encode(second, provider)
                flag = left.index(b'"format_retry":')
                self.assertLess(left.index(b'"assignment":'), flag)
                self.assertGreaterEqual(shared(left, right), flag)

    def test_exact_order_keeps_remaining_items_in_place(self):
        self.assertEqual(list(order(retry_review())), [
            'verification', 'roles', 'originals', 'task', 'zeta', 'alpha', 'assignment',
            'format_retry', 'retry', 'candidate', 'files', 'previous', 'findings',
            'test_report', 'plan_digest'])

    def test_values_and_caller_data_are_preserved(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                data = retry_review()
                before = copy.deepcopy(data)
                new = json.loads(encode(data, provider))
                self.assertEqual(new, json.loads(encode_old(data, provider)))
                self.assertEqual(new['input']['findings'], ['b', 'a'])
                self.assertEqual(data, before)
                self.assertEqual(list(data), list(before))

    def test_large_reviews_keep_existing_bytes(self):
        large_originals, large_task = review(), review()
        large_originals['originals']['a.py'] = '가' * 2000
        large_task['task']['question'] = '나' * 2000
        for provider in PROVIDERS:
            for name, data in (('originals', large_originals), ('task', large_task)):
                with self.subTest(provider=provider, large=name):
                    self.assertEqual(encode(data, provider), encode_old(data, provider))

    def test_combined_size_boundary(self):
        body = review()
        used = _size(body['task']) + _size(body['originals'])
        body['task']['question'] += 'x' * (4095 - used)
        self.assertEqual(next(iter(order(body))), 'verification')
        body['task']['question'] += 'x'
        self.assertIs(order(body), body)

    def test_malformed_fields_are_unchanged(self):
        for key in ('task', 'originals', 'candidate', 'assignment'):
            with self.subTest(malformed=key):
                body = review()
                body[key] = 'bad'
                self.assertIs(order(body), body)
            with self.subTest(missing=key):
                body = review()
                del body[key]
                self.assertIs(order(body), body)

    def test_missing_assignment_hash_is_unchanged(self):
        body = review()
        del body['assignment']['sha256']
        self.assertIs(order(body), body)

    def test_compacted_originals_are_unchanged(self):
        body = dict(review(), original_copy_of={'b.py': 'a.py'})
        self.assertIs(order(body), body)
        body = review()
        full = dict(body['originals'], **{'b.py': 'omitted'})
        self.assertIs(order(body, originals=full), body)

    def test_other_calls_are_unchanged(self):
        body = review()
        self.assertIs(order(body, provider=None), body)
        self.assertIs(order(body, provider='other'), body)
        self.assertIs(order(body, final_lane=0), body)
        plural = dict(review(), tasks=[])
        self.assertIs(order(plural), plural)
        research = {'evidence': [], 'context': {}, 'selected': [], 'limitations': []}
        self.assertIs(order(research), research)


if __name__ == '__main__':
    unittest.main()
