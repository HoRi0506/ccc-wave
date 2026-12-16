import unittest
from unittest.mock import Mock, patch
from github_docs import resolve
import public_search as web
from doc_excerpt import excerpts

SHA = 'a' * 40
SPEC = dict(catalog='github-docs', repo='owner/project', commit=SHA,
            paths=['docs/en/intro.md'], queries=['first', 'second'])


class Documents(unittest.TestCase):
    def test_select_and_cite(self):
        with patch.object(web, '_read', return_value='zero\nstart\nSECOND\nend') as read:
            item, = web.search(SPEC, {'choice': 2})
        read.assert_called_once_with('raw.githubusercontent.com',
                                     f'/owner/project/{SHA}/docs/en/intro.md', plain=True)
        self.assertEqual(item['url'], f'https://github.com/owner/project/blob/{SHA}/docs/en/intro.md#L2-L4')
        self.assertEqual(item['excerpt'], 'start SECOND end')
        self.assertIsNone(item['published'])

    def test_no_arbitrary_urls(self):
        with patch.object(web, '_read') as read:
            for update in [dict(repo='token@host/repo'), dict(commit='main'), dict(commit='x'*40),
                           dict(repo='a/b.git'), dict(extra=0), dict(paths=[]),
                           dict(paths=['a.md']*2), dict(paths=['a.md','b.md','c.md'])] + [
                               dict(paths=[p]) for p in ('/a.md','../a.md','a/.git/a.md','a%2fb.md',
                                                         'a?b.md','a#b.md','a.py','a\\b.md')]:
                with self.subTest(update=update), self.assertRaises(ValueError):
                    web.search(dict(SPEC, **update), {'choice': 1})
            for choice in (0, True, 3):
                with self.assertRaises(ValueError):
                    web.search(SPEC, {'choice': choice})
            read.assert_not_called()

    def test_response(self):
        for body in (b'first\x00', b'first\xff', b'none', b'first'+b' '*web.MAX_BYTES):
            with patch.object(web, 'HTTPSConnection') as conn, self.assertRaises(ValueError):
                resp = conn.return_value.getresponse.return_value.__enter__.return_value
                resp.status, resp.read.return_value = 200, body
                web.search(SPEC, {'choice': 1})
            self.assertNotIn('Authorization', conn.return_value.request.call_args.kwargs['headers'])
            conn.return_value.close.assert_called_once()

    def test_resolver(self):
        read = Mock(return_value=[dict(sha=SHA, author='ignored')])
        self.assertEqual(resolve('x/y', read), dict(repo='x/y', commit=SHA, model_calls=0))
        read.assert_called_once_with('api.github.com', '/repos/x/y/commits?per_page=1')
        for data in ([], {}, [dict(sha='HEAD')], [dict(sha=SHA)]*2):
            with self.assertRaises(ValueError):
                resolve('x/y', lambda *_: data)

    def test_line_boundaries(self):
        self.assertEqual(excerpts('one', ' \t'), [])
        self.assertEqual(excerpts('\ntwo\n', 'two'), [(1, 3, 'two')])
        self.assertEqual(excerpts('x'*900, 'x')[0][:2], (1,1))
