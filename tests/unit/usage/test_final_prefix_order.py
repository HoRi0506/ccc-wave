import copy
import json
import os
import sys
import unittest
from pathlib import Path

# Appended last, so paths configured by the test runner keep priority.
WAVE = Path(__file__).resolve().parents[3] / 'wave'
for folder in sorted({str(p.parent) for p in WAVE.rglob('*.py')}):
    if folder not in sys.path:
        sys.path.append(folder)

from prefix_order import MIN_BYTES, originals_first  # noqa: E402
from prompt_bytes import prompt_bytes  # noqa: E402

CONTRACT = 'Review the merged tree.'
LARGE = 'value = 1\n' * 800


def packet(question='Check x.', originals=None):
    originals = {'x.py': LARGE} if originals is None else originals
    return {'tasks': [{'files': sorted(originals), 'question': question}],
            'originals': originals,
            'files': {'x.py': 'value = 2\n'},
            'checks': [],
            'plan_digest': 'd' * 64}


def default(data):
    return prompt_bytes(CONTRACT, data, final_lane=1)


def claude(data):
    return prompt_bytes(CONTRACT, data, final_lane=1, review_provider='claude')


class PromptTests(unittest.TestCase):
    def test_longer_common_prefix(self):
        packets = [packet('Alpha behavior?'), packet('Beta behavior?')]
        before = os.path.commonprefix([default(p) for p in packets])
        after = os.path.commonprefix([claude(p) for p in packets])
        self.assertGreater(len(after), len(before))
        source = json.dumps(packets[0]['originals'], separators=(',', ':')).encode()
        self.assertIn(source, after)
        self.assertNotIn(source, before)

    def test_only_field_order_changes(self):
        data = packet()
        saved = copy.deepcopy(data)
        old, new = json.loads(default(data)), json.loads(claude(data))
        self.assertEqual(old, new)
        self.assertEqual(list(old), list(new))
        self.assertEqual(data, saved)
        rest = [k for k in old['input'] if k != 'originals']
        self.assertEqual(list(new['input']), ['originals'] + rest)
        self.assertNotEqual(next(iter(old['input'])), 'originals')

    def test_small_originals_are_byte_identical(self):
        data = packet(originals={'x.py': 'value = 1\n'})
        self.assertEqual(default(data), claude(data))

    def test_aliased_originals_are_byte_identical(self):
        data = packet(originals={'x.py': LARGE, 'y.py': LARGE})
        self.assertIn('original_copy_of', json.loads(default(data))['input'])
        self.assertEqual(default(data), claude(data))

    def test_other_paths_are_unchanged(self):
        data = packet()
        self.assertEqual(default(data), prompt_bytes(
            CONTRACT, data, final_lane=1, review_provider='codex'))
        self.assertEqual(prompt_bytes(CONTRACT, data, review_provider='codex'),
                         prompt_bytes(CONTRACT, data, review_provider='claude'))

    def test_none_source_still_raises(self):
        data = packet(originals={'x.py': None, 'y.py': LARGE})
        for build in (default, claude):
            with self.subTest(build=build.__name__), self.assertRaises(TypeError):
                build(data)


class HelperTests(unittest.TestCase):
    def test_size_boundary(self):
        body = {'tasks': [], 'originals': {'x.py': 'x'}, 'files': {}}
        self.assertIs(originals_first(body, lambda _: MIN_BYTES - 1), body)
        for size in (MIN_BYTES, MIN_BYTES + 1):
            seen = []
            result = originals_first(body, lambda v: seen.append(v) or size)
            self.assertEqual(list(result), ['originals', 'tasks', 'files'])
            self.assertEqual(result, body)
            self.assertEqual(seen, [body['originals']])
        self.assertEqual(MIN_BYTES, 4096)
        self.assertEqual(list(body), ['tasks', 'originals', 'files'])

    def test_malformed_originals_are_skipped(self):
        class Text(str):
            pass

        class Files(dict):
            pass

        invalid = (None, [], 'x', {}, {'x.py': None}, {'x.py': 1}, {1: 'x'},
                   {'x.py': 'x', 'y.py': None}, {Text('x.py'): 'x'},
                   {'x.py': Text('x')}, Files({'x.py': 'x'}))
        for originals in invalid:
            with self.subTest(originals=originals):
                body = {'tasks': [], 'originals': originals}
                self.assertIs(originals_first(body, lambda _: MIN_BYTES), body)

    def test_missing_or_aliased_originals_are_skipped(self):
        for body in ({'tasks': []},
                     {'tasks': [], 'originals': {'x.py': 'x'},
                      'original_copy_of': {'y.py': 'x.py'}}):
            with self.subTest(body=body):
                self.assertIs(originals_first(body, lambda _: MIN_BYTES), body)


if __name__ == '__main__':
    unittest.main()
