import copy
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

WAVE = Path(__file__).resolve().parents[3] / 'wave'
for folder in sorted({str(p.parent) for p in WAVE.rglob('*.py')}):
    if folder not in sys.path:
        sys.path.append(folder)

from prompt_bytes import peer_prompt, prompt_bytes  # noqa: E402
from unchanged_files import NOTE, compact  # noqa: E402

CONTRACT = 'Review the merged tree.'


def wire(value):
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def packet(newline='\n', trailing=True, replacement='été'):
    old = ''.join('item_%03d = "café"%s' % (i, newline) for i in range(240))
    if not trailing:
        old = old[:-len(newline)]
    return {'tasks': [{'files': ['x.py'], 'question': 'Check x.'},
                      {'files': ['y.py'], 'question': 'Check y.'}],
            'originals': {'x.py': old, 'y.py': old + newline + '# y' + newline},
            'files': {'x.py': old.replace('item_120 = "café"',
                                        'item_120 = "%s"' % replacement)},
            'checks': 'passed', 'plan_digest': 'd' * 64}


def apply(data, provider='codex', lane=1):
    envelope = {'contract': CONTRACT, 'input': data}
    return envelope, compact(envelope, data, final_lane=lane, review_provider=provider)


def reconstruct(old, edit):
    lines = old.splitlines(keepends=True)
    start = edit['prefix_lines']
    end = len(lines) - edit['suffix_lines']
    assert 0 <= start <= end <= len(lines)
    assert ''.join(lines[start:end]) == edit['removed_text']
    return ''.join(lines[:start]) + edit['replacement_text'] + ''.join(lines[end:])


class UnchangedFilesTests(unittest.TestCase):
    def test_production_final_packets_both_providers_and_lanes(self):
        for provider in ('codex', 'claude'):
            for lane in (1, 2):
                with self.subTest(provider=provider, lane=lane):
                    data = packet()
                    saved = copy.deepcopy(data)
                    with patch('unchanged_files.compact', side_effect=lambda e, *a, **k: e):
                        baseline = peer_prompt(CONTRACT, data, 'final', lane,
                                               {'provider': provider})
                    rendered = peer_prompt(CONTRACT, data, 'final', lane,
                                           {'provider': provider})
                    before, after = json.loads(baseline), json.loads(rendered)
                    self.assertLess(len(rendered), len(baseline))
                    self.assertEqual(after.pop('file_edits_note'), NOTE)
                    self.assertEqual(after['input']['files'], {})
                    edits = after['input'].pop('file_edits')
                    for path, edit in edits.items():
                        after['input']['files'][path] = reconstruct(
                            after['input']['originals'][path], edit)
                    self.assertEqual(after, before)
                    self.assertEqual(data, saved)
                    self.assertEqual(list(json.loads(rendered))[-1], 'file_edits_note')

    def test_original_prefix_is_stable_against_helper_no_op(self):
        for provider in ('codex', 'claude'):
            packets = [packet(replacement=value) for value in ('été', '雪')]
            with patch('unchanged_files.compact', side_effect=lambda e, *a, **k: e):
                baseline = [prompt_bytes(CONTRACT, p, final_lane=1,
                                         review_provider=provider) for p in packets]
            rendered = [prompt_bytes(CONTRACT, p, final_lane=1,
                                     review_provider=provider) for p in packets]
            originals = wire(packets[0]['originals'])
            for prompts in (baseline, rendered):
                self.assertIn(originals, os.path.commonprefix(prompts))
            end = baseline[0].index(originals) + len(originals)
            self.assertEqual(baseline[0][:end], rendered[0][:end])

    def test_unicode_line_endings_and_missing_final_newline(self):
        for newline in ('\n', '\r\n', '\r'):
            for trailing in (True, False):
                with self.subTest(newline=newline, trailing=trailing):
                    data = packet(newline, trailing)
                    before, after = apply(data)
                    self.assertIsNot(before, after)
                    edit = after['input']['file_edits']['x.py']
                    self.assertEqual(reconstruct(data['originals']['x.py'], edit),
                                     data['files']['x.py'])
                    self.assertEqual(after['input']['originals'], data['originals'])
                    self.assertLess(len(wire(after)), len(wire(before)))

    def test_nonoverlap_and_empty_middles(self):
        old = 'same\n' * 400
        for new in (old + 'added', 'added\n' + old, 'same\n' * 300):
            with self.subTest(new_length=len(new)):
                data = packet()
                data['originals']['x.py'] = old
                data['files']['x.py'] = new
                before, after = apply(data)
                self.assertIsNot(before, after)
                self.assertEqual(reconstruct(old, after['input']['file_edits']['x.py']), new)

    def test_shared_character_and_original_size_boundaries(self):
        for shared, length, expected in ((511, 1024, False), (512, 1023, False),
                                         (512, 1024, True)):
            data = packet()
            prefix = 'é' * (shared - 257) + '\n'
            suffix = '雪' * 255 + '\n'
            middle = 'x' * (length - shared - 1) + '\n'
            data['originals']['x.py'] = prefix + middle + suffix
            data['files']['x.py'] = prefix + 'new\n' + suffix
            before, after = apply(data)
            with self.subTest(shared=shared, length=length):
                self.assertEqual(after is not before, expected)
                if expected:
                    self.assertEqual(reconstruct(data['originals']['x.py'],
                                                after['input']['file_edits']['x.py']),
                                     data['files']['x.py'])

    def test_whole_wire_note_overhead_can_reject_smaller_entry(self):
        data = packet()
        prefix, suffix = 'a' * 500 + '\n', 'z' * 500 + '\n'
        data['originals']['x.py'] = prefix + 'x' * 800 + '\n' + suffix
        data['files']['x.py'] = prefix + 'new\n' + suffix
        before, after = apply(data)
        self.assertIs(after, before)

    def test_growing_edit_does_not_block_other_file(self):
        data = packet()
        old = 'a' * 256 + '\n' + 'x' * 4000 + '\n' + 'z' * 256 + '\n'
        data['originals']['y.py'] = old
        data['files']['y.py'] = 'a' * 256 + '\nnew\n' + 'z' * 256 + '\n'
        before, after = apply(data)
        self.assertIsNot(after, before)
        self.assertEqual(list(after['input']['file_edits']), ['x.py'])
        self.assertEqual(after['input']['files'], {'y.py': data['files']['y.py']})

    def test_single_task_reconstructs_exactly_for_both_providers(self):
        data = packet()
        data['tasks'] = [{'files': ['x.py'], 'question': 'Check x.'}]
        data['originals'] = {'x.py': data['originals']['x.py']}
        self.assertGreaterEqual(len(data['originals']['x.py']), 1024)
        self.assertGreaterEqual(len(data['files']['x.py']), 1024)
        saved = copy.deepcopy(data)
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                with patch('unchanged_files.compact', side_effect=lambda e, *a, **k: e):
                    baseline = prompt_bytes(CONTRACT, data, final_lane=1,
                                            review_provider=provider)
                rendered = prompt_bytes(CONTRACT, data, final_lane=1,
                                        review_provider=provider)
                self.assertLess(len(rendered), len(baseline))
                after = json.loads(rendered)
                self.assertEqual(after.pop('file_edits_note'), NOTE)
                self.assertEqual(after['input']['files'], {})
                edits = after['input'].pop('file_edits')
                self.assertEqual(list(edits), ['x.py'])
                after['input']['files']['x.py'] = reconstruct(
                    after['input']['originals']['x.py'], edits['x.py'])
                self.assertEqual(after['input']['files'], saved['files'])
                self.assertEqual(after, json.loads(baseline))
                self.assertEqual(data, saved)

    def test_malformed_and_colliding_packets_are_unchanged(self):
        class Files(dict):
            pass

        class Text(str):
            pass

        invalid = [('checks', []), ('checks', True), ('checks', 'Passed'),
                   ('tasks', []), ('tasks', [{'files': []}]),
                   ('tasks', [{'files': []}, {'files': ['y.py']}]),
                   ('tasks', [{'files': 'x.py'}, {'files': ['y.py']}]),
                   ('tasks', [{'files': [1]}, {'files': ['y.py']}]),
                   ('originals', None), ('originals', {'x.py': None}),
                   ('originals', Files(packet()['originals'])),
                   ('originals', {Text('x.py'): packet()['originals']['x.py']}),
                   ('files', {'x.py': 1}), ('files', {'x.py': Text('text')}),
                   ('file_edits', {}), ('file_edits_note', ''), ('original_copy_of', {})]
        for key, value in invalid:
            data = packet()
            data[key] = value
            with self.subTest(key=key, value_type=type(value)):
                before, after = apply(data)
                self.assertIs(after, before)
        for provider, lane in (('unknown', 1), ('codex', None), ('claude', True),
                               ('codex', 0), ('claude', 3)):
            before, after = apply(packet(), provider, lane)
            self.assertIs(after, before)

    def test_unmodified_new_and_small_files_remain_explicit(self):
        data = packet()
        data['files'] = {'x.py': data['originals']['x.py'], 'new.py': 'new\n'}
        before, after = apply(data)
        self.assertIs(after, before)
        data['originals']['x.py'] = 'small\n'
        data['files']['x.py'] = 'changed\n'
        before, after = apply(data)
        self.assertIs(after, before)

    def test_transport_skips_aliases_subclasses_and_nonfinal(self):
        class Files(dict):
            pass

        aliased, subclassed = packet(), packet()
        aliased['originals']['y.py'] = aliased['originals']['x.py']
        subclassed['originals'] = Files(subclassed['originals'])
        for data in (aliased, subclassed):
            for provider in ('codex', 'claude', 'unknown'):
                with patch('unchanged_files.compact', side_effect=lambda e, *a, **k: e):
                    baseline = prompt_bytes(CONTRACT, data, final_lane=1,
                                            review_provider=provider)
                self.assertEqual(baseline, prompt_bytes(
                    CONTRACT, data, final_lane=1, review_provider=provider))
        for provider in ('codex', 'claude'):
            for stage in ('work', 'review', 'explore', 'checks'):
                with patch('unchanged_files.compact') as helper:
                    peer_prompt(CONTRACT, packet(), stage, 1, {'provider': provider})
                helper.assert_not_called()


if __name__ == '__main__':
    unittest.main()
