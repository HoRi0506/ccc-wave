"""Offline public search gates, source binding and parallel review."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'wave'))
import flow
import plan
import public_search as web
from paper_sources import papers


def task(provider='codex', catalog='wiki-en'):
    return dict(provider=provider, question='Find a definition',
                search=dict(catalog=catalog, queries=['Object detection', 'Computer vision']))


def page(n=5):
    return dict(query=dict(pages={'1':dict(ns=0, title='Item', extract='Summary\nonly', lastrevid=n)}))


class Catalog(unittest.TestCase):
    def test_invalid_query_or_selection_never_connects(self):
        with patch.object(web, '_read') as read:
            for query in ['https://example.org','secret@host', 'x&token=1', 'q\n', 'a'*97, '../']:
                with self.assertRaises(ValueError):
                    web.search(dict(catalog='wiki-en', queries=[query]), dict(choice=1))
            for decision in [dict(choice=True), dict(choice=0), dict(choice=3),
                             dict(choice=1,url='https://example.org'), {}]:
                with self.assertRaises(ValueError):
                    web.search(task()['search'], decision)
            read.assert_not_called()

    def test_only_chosen_query_and_fixed_revision(self):
        with patch.object(web, '_read', return_value=page()) as read:
            data = web.search(task()['search'], dict(choice=2))
        host, path = read.call_args.args
        self.assertEqual(host, 'en.wikipedia.org')
        self.assertIn('gsrsearch=Computer+vision', path)
        self.assertNotIn('Object', path)
        self.assertEqual(data[0]['url'], 'https://en.wikipedia.org/w/index.php?oldid=5')
        self.assertEqual(data[0]['excerpt'], 'Summary only')

    def test_empty_or_malformed(self):
        for data in [{}, page(True), page(0), None, {'query':{'pages':[]}}]:
            with patch.object(web, '_read', return_value=data), self.assertRaises(ValueError):
                web.search(task()['search'], dict(choice=1))

    def test_redirect_and_size_rejected(self):
        for status, body in [(302, b'{}'), (200, b' ' * web.MAX_BYTES + b'{}'), (200,b'!')]:
            with patch.object(web, 'HTTPSConnection') as conn, self.assertRaises(ValueError):
                response = conn.return_value.getresponse.return_value.__enter__.return_value
                response.status = status
                response.read.return_value = body
                web._read('en.wikipedia.org', '/')
            conn.return_value.request.assert_called_once()
            conn.return_value.close.assert_called_once()

    def test_papers(self):
        base = dict(DOI='10.1234/foo',title=['A\nB'],publisher='P',
                    published={'date-parts':[[2022]]})
        items = [dict(base, DOI='10.1234/..'), dict(base, published={'date-parts':[[2050]]}),
                 base, dict(base, DOI='10.1234/FOO')]
        self.assertEqual(papers(items, '2025-01-01'), [dict(url='https://doi.org/10.1234/foo',
            excerpt='Title: A B | Publisher: P | Year: 2022', published=None,
            checked='2025-01-01', locator='Crossref metadata')])


class Discovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.peers = Mock(folder=Path(tmp.name), cancel=threading.Event())
        self.plan = dict(mode='research', level='full', sources=[], tasks=[task()])
        self.peers.call.side_effect = self.call

    def call(self, stage, lane, role, instruction, data):
        if stage == 'explore':
            return dict(choice=1)
        source = dict(data['sources'][0])
        source.pop('excerpt')
        claim = dict(source, key='definition', value='summary', conditions={}, critical=True)
        return dict(question=data['question'], claims=[claim], limitations=['secondary'])

    def run_plan(self):
        roles, inputs = plan.prepare(self.plan)
        return flow.collect(self.peers, self.plan, roles, inputs)

    def test_parallel_and_review_modes(self):
        self.plan['tasks'].append(task('claude', 'wiki-ko'))
        for mode in ('full', 'light', 'selective'):
            self.plan['level'] = mode
            barrier = threading.Barrier(2)
            def read(host, path):
                barrier.wait()
                return page()
            with patch.object(web, '_read', side_effect=read):
                result = self.run_plan()
            self.assertEqual([r['lane'] for r in result['evidence']], [1,2])
            self.assertEqual(self.peers.approve.call_count, 0 if mode=='light' else 2)
            for lane in (1,2):
                f = self.peers.folder/f'evidence-{lane}.json'
                self.assertEqual(json.loads(f.read_text()), result['evidence'][lane-1])
                f.unlink()
            self.peers.reset_mock()

    def test_supplied_sources_do_not_search(self):
        self.plan['tasks'][0].pop('search')
        self.plan['sources'] = web._wiki(page(), 'en.wikipedia.org', '2025-01-01')
        with patch.object(web, '_read') as read:
            self.assertNotIn('evidence', self.run_plan())
            read.assert_not_called()
        self.plan['tasks'] = [task()]
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_cannot_invent_citation(self):
        def fake(*args):
            result = self.call(*args)
            if 'claims' in result:
                result['claims'][0]['url'] = 'https://example.org/other'
            return result
        self.peers.call.side_effect = fake
        with patch.object(web, '_read', return_value=page()), self.assertRaisesRegex(ValueError,'unknown citation'):
            self.run_plan()
        self.peers.approve.assert_not_called()

    def test_stop_before_external_read(self):
        (self.peers.folder/'STOP').touch()
        with patch.object(web, '_read') as read, self.assertRaisesRegex(ValueError,'stop requested'):
            self.run_plan()
        read.assert_not_called()
