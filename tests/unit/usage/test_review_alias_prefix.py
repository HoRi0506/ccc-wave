import copy
import json
import unittest
from unittest.mock import patch

from peer_context import reduce_candidate, reduce_review
from prompt_bytes import prompt_bytes
from transport_order import MIN_ORIGINALS_BYTES, small_review_order


def encoded_size(value):
    return len(json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode())


class ReviewAliasPrefixTests(unittest.TestCase):
    def review_data(self, original_size, duplicate=True):
        edited = 'candidate edit\n' * 800
        return {
            'verification': 'Review source only.',
            'roles': [],
            'assignment': {
                'instructions': 'Review each assigned path.',
                'role_id': 'reviewer',
                'sha256': 'a' * 64,
            },
            'originals': {'a.py': 'O' * original_size, 'b.py': 'O' * original_size},
            'task': {'files': ['a.py', 'b.py'], 'question': 'Check these edits.'},
            'candidate': {
                'files': {'a.py': edited, 'b.py': edited if duplicate else edited + 'changed'},
                'summary': 'Preserve candidate metadata.',
            },
            'metadata': {'preserved': True},
            'plan_digest': 'b' * 64,
        }

    def expanded_input(self, envelope):
        body = copy.deepcopy(envelope['input'])
        for alias, field in (('original_copy_of', 'originals'),
                             ('candidate_copy_of', 'candidate')):
            references = body.pop(alias, {})
            if references:
                values = body[field] if field == 'originals' else body[field]['files']
                for path, retained in references.items():
                    self.assertNotIn(path, values)
                    self.assertIn(retained, values)
                    values[path] = values[retained]
        return body

    def test_retry_candidate_toggle_keeps_prefix_and_expands_losslessly(self):
        for provider in ('codex', 'claude'):
            for original_size in (800, 8192):
                prefixes = []
                contracts = []
                for retry, duplicate in enumerate((True, False, True)):
                    with self.subTest(provider=provider, size=original_size, retry=retry):
                        data = self.review_data(original_size, duplicate)
                        if retry:
                            data['previous'] = {'files': {'a.py': 'previous proposal'}}
                            data['findings'] = ['Recheck both paths.']
                        if retry == 2:
                            data['test_report'] = 'Source checks completed.'
                        before = copy.deepcopy(data)
                        with patch('peer_context.reduce_candidate',
                                   wraps=reduce_candidate) as compact_candidate:
                            packet = prompt_bytes('Review safely.', data,
                                                  review_provider=provider)
                        compact_candidate.assert_called_once()
                        envelope = json.loads(packet)
                        body = envelope['input']
                        boundary = packet.index(b'"candidate":') + len(b'"candidate":')
                        prefixes.append(packet[:boundary])
                        contracts.append(envelope['contract'])
                        self.assertEqual(data, before)
                        self.assertEqual(self.expanded_input(envelope), before)
                        self.assertEqual('candidate_copy_of' in body, duplicate)
                        self.assertEqual('review_note' in envelope, duplicate)
                        self.assertEqual('original_copy_of' in body, provider == 'claude')
                        if duplicate:
                            keys = list(body)
                            self.assertLess(keys.index('candidate'), keys.index('candidate_copy_of'))
                            self.assertLess(packet.index(b'"input":'),
                                            packet.index(b'"review_note":'))
                            self.assertIn('candidate_copy_of', envelope['review_note'])
                        self.assertNotIn('candidate_copy_of', envelope['contract'])
                self.assertEqual(prefixes, [prefixes[0]] * 3)
                self.assertEqual(contracts, [contracts[0]] * 3)

    def test_small_assigned_order_keeps_candidate_alias_after_candidate(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                body = self.review_data(20)
                body['candidate_copy_of'] = {'b.py': 'a.py'}
                body['findings'] = ['Evidence stays after the candidate.']
                before = copy.deepcopy(body)
                self.assertLess(encoded_size(body['task']) + encoded_size(body['originals']),
                                MIN_ORIGINALS_BYTES)
                result = small_review_order(body, encoded_size, originals=body['originals'],
                                            review_provider=provider)
                keys = list(result)
                self.assertLess(keys.index('assignment'), keys.index('candidate'))
                self.assertLess(keys.index('candidate'), keys.index('candidate_copy_of'))
                self.assertLess(keys.index('candidate_copy_of'), keys.index('findings'))
                self.assertEqual(result, before)
                self.assertEqual(body, before)

    def test_tiny_duplicate_candidates_do_not_add_alias_or_note(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                data = self.review_data(800)
                data['candidate']['files'] = {'a.py': 'x', 'b.py': 'x'}
                before = copy.deepcopy(data)
                envelope = json.loads(prompt_bytes('Review.', data, review_provider=provider))
                self.assertNotIn('candidate_copy_of', envelope['input'])
                self.assertNotIn('review_note', envelope)
                self.assertEqual(self.expanded_input(envelope), before)
                self.assertEqual(data, before)

    def test_candidate_savings_must_pay_for_trailing_note(self):
        body = {'candidate': {'files': {'a': 'same' * 10, 'b': 'same' * 10}}}
        reduced = {'candidate': {'files': {'a': 'same' * 10}},
                   'candidate_copy_of': {'b': 'a'}}
        envelope = {'contract': 'Review.', 'input': body}
        before = copy.deepcopy(envelope)
        self.assertLess(encoded_size(reduced), encoded_size(body))
        with patch('peer_context.candidates', return_value=reduced):
            self.assertIs(reduce_candidate(envelope, encoded_size), envelope)
        self.assertEqual(envelope, before)

    def test_original_aliases_are_independent_of_candidate_shape(self):
        for candidate in (None, {}, {'summary': 'No files'}, {'files': None}, {'files': []}):
            with self.subTest(candidate=candidate):
                data = self.review_data(8192)
                data['candidate'] = candidate
                before = copy.deepcopy(data)
                with patch('peer_context.candidates',
                           side_effect=AssertionError('Original reduction inspected candidates')):
                    reduced, contract = reduce_review(data, 'Review.', encoded_size)
                self.assertIn('original_copy_of', reduced)
                self.assertIn('original_copy_of', contract)
                self.assertEqual(reduced['candidate'], candidate)
                for provider in ('codex', 'claude'):
                    envelope = json.loads(prompt_bytes('Review.', data,
                                                      review_provider=provider))
                    self.assertEqual('original_copy_of' in envelope['input'],
                                     provider == 'claude')
                    self.assertEqual(self.expanded_input(envelope), before)
                self.assertEqual(data, before)

    def test_final_lane_and_worker_bypass_peer_aliasing(self):
        with patch('peer_context.reduce_candidate',
                   side_effect=AssertionError('Unexpected peer candidate reduction')):
            with patch('peer_context.reduce_review',
                       side_effect=AssertionError('Unexpected peer original reduction')):
                for provider in ('codex', 'claude'):
                    for original_size in (800, 8192):
                        with self.subTest(provider=provider, size=original_size):
                            data = self.review_data(original_size)
                            before = copy.deepcopy(data)
                            envelope = json.loads(prompt_bytes('Review.', data, final_lane=0,
                                                              review_provider=provider))
                            self.assertEqual(envelope['input'], before)
                            self.assertEqual(envelope['contract'], 'Review.')
                            self.assertNotIn('review_note', envelope)
                            self.assertEqual(data, before)
                    worker = {'sources': {'a.py': 'original'},
                              'task': {'files': ['a.py'], 'question': 'Edit this file.'}}
                    before = copy.deepcopy(worker)
                    envelope = json.loads(prompt_bytes('Work.', worker,
                                                      worker_provider=provider))
                    self.assertEqual(envelope['input'], before)
                    self.assertEqual(envelope['contract'], 'Work.')
                    self.assertNotIn('review_note', envelope)
                    self.assertEqual(worker, before)

    def test_unsupported_provider_preserves_review_fields(self):
        data = self.review_data(8192)
        before = copy.deepcopy(data)
        envelope = json.loads(prompt_bytes('Review.', data, review_provider='other'))
        self.assertEqual(envelope, {'contract': 'Review.', 'input': before})
        self.assertEqual(data, before)


if __name__ == '__main__':
    unittest.main()
