"""Public label tests."""
import os
import unicodedata
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"wave"))
from unittest import mock

from public_labels import captions, for_plan

DEV = ['개발 세션', '코드 변경과 검증', '첫 번째 작업', '두 번째 작업']
RES = ['자료 조사', '근거 수집과 비교', '첫 번째 조사', '두 번째 조사']


class ListTitleTests(unittest.TestCase):
    def test_japanese_and_chinese_titles(self):
        self.assertEqual(captions(['漢字','保存する'])[:2], ['漢字','保存する'])

    def test_mixed_titles_accepted(self):
        out = captions(['Python 3 점검', 'API', '개발', 'Go 2'], parallel=True)
        self.assertEqual(out, ['Python 3 점검', 'API', '개발', 'Go 2'])

    def test_nfd_hangul_preserved(self):
        nfd = unicodedata.normalize('NFD', '한글 제목')
        self.assertNotEqual(nfd, '한글 제목')
        self.assertEqual(captions([nfd])[0], '한글 제목')

    def test_outer_whitespace_stripped(self):
        self.assertEqual(captions(['  API \n'])[0], 'API')

    def test_rejected_values(self):
        bad = ['user@example', '/example/project', 'src/app.py',
               'C:\\work', '줄\x07바꿈', '탭\t중간', '제어\x00', '12345',
               '1 2 3', 'A' * 16, 'abcdefgh12345678', '토큰abcdefgh12345678',
               '가' * 25, 'a' * 25, '', '   ', 'ÀB', '제목!']
        for value in bad:
            with self.subTest(value=value):
                self.assertEqual(captions([value], parallel=True), DEV)

    def test_boundaries_accepted(self):
        good = ['a' * 15, 'abcdefgh 12345678', '가' * 24,
                '토큰abcdefgh가ijklmnop', 'v2', '3단계']
        for value in good:
            with self.subTest(value=value):
                self.assertEqual(captions([value])[0], value)

    def test_only_invalid_slot_defaults(self):
        out = captions(['좋은 제목', 'bad@host', 'Go 작업', 'Rust'],
                       parallel=True)
        self.assertEqual(out, ['좋은 제목', DEV[1], 'Go 작업', 'Rust'])

    def test_non_string_items_default(self):
        out = captions([None, 3, 'API'], parallel=True)
        self.assertEqual(out, [DEV[0], DEV[1], 'API', DEV[3]])

    def test_single_task_last_empty(self):
        out = captions(['A', 'B', 'C', 'D'])
        self.assertEqual(out, ['A', 'B', 'C', ''])

    def test_parallel_fills_missing_last(self):
        self.assertEqual(captions(['API'], parallel=True)[3], DEV[3])
        self.assertEqual(captions(['A', 'B', 'C', ''], parallel=True)[3],
                         DEV[3])

    def test_too_many_all_default(self):
        self.assertEqual(captions(['A', 'B', 'C', 'D', 'E'], parallel=True),
                         DEV)

    def test_research_defaults(self):
        self.assertEqual(captions([], research=True, parallel=True), RES)

    def test_always_four_strings(self):
        for value in (None, 5, [], ['x@y'], 'a|b', ['A'] * 9):
            out = captions(value)
            self.assertEqual(len(out), 4)
            self.assertTrue(all(isinstance(v, str) for v in out))


class StringPolicyTests(unittest.TestCase):
    def test_string_stays_hangul_only(self):
        out = captions('Python 점검|개발|API', parallel=True)
        self.assertEqual(out, [DEV[0], '개발', DEV[2], DEV[3]])

    def test_string_too_many_parts(self):
        self.assertEqual(captions('가|나|다|라|마', parallel=True), DEV)


class PlanTests(unittest.TestCase):
    def test_env_used_with_hangul_policy(self):
        env = {'CCC_PUBLIC_TITLES': '환경 제목|API'}
        with mock.patch.dict(os.environ, env, clear=True):
            out = for_plan({})
        self.assertEqual(out, ['환경 제목', DEV[1], DEV[2], ''])

    def test_plan_titles_override_env(self):
        env = {'CCC_PUBLIC_TITLES': '환경 제목'}
        with mock.patch.dict(os.environ, env, clear=True):
            out = for_plan({'titles': ['API 점검']})
        self.assertEqual(out[0], 'API 점검')

    def test_explicit_none_titles_ignore_env(self):
        env = {'CCC_PUBLIC_TITLES': '환경 제목|두번째 제목'}
        with mock.patch.dict(os.environ, env, clear=True):
            single = for_plan({'titles': None})
            pair = for_plan({'titles': None, 'tasks': [{}, {}]})
            research = for_plan({'titles': None, 'mode': 'research'})
        self.assertEqual(single, captions(None))
        self.assertEqual(single, [DEV[0], DEV[1], DEV[2], ''])
        self.assertEqual(pair, captions(None, parallel=True))
        self.assertEqual(pair, DEV)
        self.assertEqual(research, captions(None, research=True))
        for value in single + pair + research:
            self.assertNotIn('환경', value)

    def test_parallel_from_tasks(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            out = for_plan({'titles': ['A', 'B', 'C', 'D'],
                            'tasks': [{}, {}]})
            single = for_plan({'titles': ['A', 'B', 'C', 'D'],
                               'tasks': [{}]})
        self.assertEqual(out, ['A', 'B', 'C', 'D'])
        self.assertEqual(single[3], '')

    def test_research_mode(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            out = for_plan({'mode': 'research', 'tasks': [{}, {}]})
        self.assertEqual(out, RES)

    def test_source_text_not_used(self):
        plan = {'question': '비밀 프로젝트 정리', 'path': '/example/비밀',
                'prompt': '계정 정리', 'account': 'test@example',
                'tasks': [{'question': '비밀 조사'}, {'path': '비밀'}]}
        with mock.patch.dict(os.environ, {}, clear=True):
            out = for_plan(plan)
        self.assertEqual(out, DEV)
        for value in out:
            self.assertNotIn('비밀', value)
            self.assertNotIn('정리', value)


if __name__ == '__main__':
    unittest.main()
