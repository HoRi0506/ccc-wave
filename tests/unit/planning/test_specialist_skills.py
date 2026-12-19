"""Selection tests using only synthetic, isolated skill cards."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import agent_skills
import skill_metadata


class SpecialistSkillsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        patcher = mock.patch.object(agent_skills, 'ROOT', self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _card(self, key, triggers, body='ordinary body marker'):
        folder = self.root / key
        folder.mkdir(exist_ok=True)
        (folder / 'SKILL.md').write_text(
            '---\n'
            f'name: {key}\n'
            f'description: Description for {key}\n'
            f'triggers: {triggers}\n'
            '---\n'
            f'{body}\n',
            encoding='utf-8',
        )

    def _bind(self, keys, kind='implement'):
        task = {'kind': kind, 'files': [], 'skills': keys}
        node = {'id': 'node'}
        executable = {'question': 'original question'}
        agent_skills.bind(task, node, executable)
        return node, executable

    def test_parser_accepts_specialist_only_and_rejects_mixing(self):
        prefix = 'name: sample\ndescription: Sample description\ntriggers: '
        self.assertEqual(
            skill_metadata.parse(prefix + 'specialist', 'sample'),
            ('Sample description', ['specialist']),
        )
        for trigger in skill_metadata.ALLOWED_TRIGGERS:
            if trigger == 'specialist':
                continue
            with self.subTest(trigger=trigger):
                self.assertEqual(
                    skill_metadata.parse(prefix + trigger, 'sample')[1],
                    [trigger],
                )
                for mixed in (trigger + ' specialist', 'specialist ' + trigger):
                    with self.assertRaisesRegex(ValueError, 'alone'):
                        skill_metadata.parse(prefix + mixed, 'sample')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            skill_metadata.parse(prefix + 'specialist specialist', 'sample')
        self.assertEqual(
            skill_metadata.parse(prefix + 'repair tests', 'sample')[1],
            ['repair', 'tests'],
        )

    def test_catalog_keeps_existing_order_and_places_specialist_last(self):
        order = (
            'implement', 'repair', 'tests', 'evidence', 'navigation',
            'mapping', 'context', 'multi', 'specialist',
        )
        expected = []
        for index, trigger in enumerate(order):
            key = f'card-{len(order) - index}'
            self._card(key, trigger)
            expected.append(key)
        cards = agent_skills.catalog()
        self.assertEqual(list(cards), expected)
        self.assertEqual([value[1] for value in cards.values()],
                         [[trigger] for trigger in order])

    def test_auto_excludes_specialists_for_kind_and_signal(self):
        self._card('special-card', 'specialist', 'specialist body marker')
        for key in ('ordinary-a', 'ordinary-b', 'ordinary-c', 'ordinary-d'):
            self._card(key, 'implement')
        cases = (
            ('specialist', ['specialist'], []),
            ('implement', ['implement', 'specialist'],
             ['ordinary-a', 'ordinary-b', 'ordinary-c']),
        )
        for kind, hints, expected in cases:
            with self.subTest(kind=kind):
                with mock.patch.object(agent_skills, 'signals', return_value=hints) as signals:
                    with mock.patch.object(agent_skills, 'match', wraps=agent_skills.match) as match:
                        node, executable = self._bind('auto', kind=kind)
                signals.assert_called_once_with(kind, [], [])
                automatic, actual_hints = match.call_args.args
                self.assertEqual(actual_hints, hints)
                self.assertEqual(list(automatic),
                                 ['ordinary-a', 'ordinary-b', 'ordinary-c', 'ordinary-d'])
                self.assertNotIn('special-card', automatic)
                self.assertEqual(node['skills'], expected)
                self.assertNotIn('specialist body marker', executable['question'])
                if not expected:
                    self.assertEqual(node['skill_digest'], agent_skills.digest({}))
                    self.assertEqual(executable['question'], 'original question')

    def test_explicit_specialist_alone_and_with_ordinary_cards(self):
        self._card('special-card', 'specialist', 'specialist body marker')
        self._card('ordinary-a', 'implement', 'first ordinary body')
        self._card('ordinary-b', 'tests', 'second ordinary body')
        selections = (
            ['special-card'],
            ['ordinary-a', 'special-card'],
            ['special-card', 'ordinary-b', 'ordinary-a'],
        )
        with mock.patch.object(agent_skills, 'signals', side_effect=AssertionError('signals called')):
            with mock.patch.object(agent_skills, 'match', side_effect=AssertionError('match called')):
                for selected in selections:
                    with self.subTest(selected=selected):
                        node, executable = self._bind(selected)
                        self.assertEqual(node['skills'], selected)
                        positions = [executable['question'].index(f'[{key}]')
                                     for key in selected]
                        self.assertEqual(positions, sorted(positions))
                        self.assertIn('specialist body marker', executable['question'])

    def test_explicit_limit_and_duplicates_reject_before_body_reads(self):
        for key in ('ordinary-a', 'ordinary-b', 'ordinary-c'):
            self._card(key, 'implement')
        self._card('special-card', 'specialist')
        invalid = (
            ['ordinary-a', 'ordinary-b', 'ordinary-c', 'special-card'],
            ['ordinary-a', 'ordinary-a'],
            ['special-card', 'special-card'],
        )
        for selected in invalid:
            with self.subTest(selected=selected):
                node = {'id': 'node'}
                executable = {'question': 'original question'}
                task = {'skills': selected}
                with mock.patch.object(agent_skills, 'read_card', wraps=agent_skills.read_card) as reader:
                    with self.assertRaisesRegex((Exception, SystemExit), 'invalid internal skills'):
                        agent_skills.bind(task, node, executable)
                self.assertFalse(any(call.kwargs.get('body') for call in reader.call_args_list))
                self.assertEqual(node, {'id': 'node'})
                self.assertEqual(executable, {'question': 'original question'})

    def test_only_selected_bodies_are_read_injected_and_digested(self):
        self._card('selected-card', 'implement', 'selected body marker')
        self._card('special-card', 'specialist', 'specialist body marker')
        self._card('unselected-card', 'repair', 'unselected body marker')
        selected = ['special-card', 'selected-card']
        with mock.patch.object(agent_skills, 'read_card', wraps=agent_skills.read_card) as reader:
            node, executable = self._bind(selected)
        body_reads = [call.args[0] for call in reader.call_args_list
                      if call.kwargs.get('body')]
        self.assertEqual(body_reads, selected)
        self.assertIn('[special-card] specialist body marker', executable['question'])
        self.assertIn('[selected-card] selected body marker', executable['question'])
        self.assertNotIn('unselected body marker', executable['question'])
        self.assertEqual(node['skill_digest'], agent_skills.digest({
            'special-card': 'specialist body marker',
            'selected-card': 'selected body marker',
        }))
        self._card('unselected-card', 'repair', 'changed unselected body')
        unchanged, _ = self._bind(selected)
        self.assertEqual(unchanged['skill_digest'], node['skill_digest'])
        self._card('special-card', 'specialist', 'changed specialist body')
        changed, executable = self._bind(selected)
        self.assertNotEqual(changed['skill_digest'], node['skill_digest'])
        self.assertIn('changed specialist body', executable['question'])

    def test_empty_explicit_selection_keeps_question_and_reads_no_bodies(self):
        self._card('special-card', 'specialist')
        with mock.patch.object(agent_skills, 'read_card', wraps=agent_skills.read_card) as reader:
            node, executable = self._bind([])
        self.assertFalse(any(call.kwargs.get('body') for call in reader.call_args_list))
        self.assertEqual(node['skills'], [])
        self.assertEqual(node['skill_digest'], agent_skills.digest({}))
        self.assertEqual(executable, {'question': 'original question'})

    def test_missing_skills_leaves_node_and_executable_unchanged(self):
        node = {'id': 'node', 'skills': ['existing'], 'skill_digest': 'existing digest'}
        executable = {'question': 'original question', 'other': 'preserved'}
        expected_node = dict(node)
        expected_executable = dict(executable)
        with mock.patch.object(agent_skills, 'catalog', side_effect=AssertionError('catalog called')):
            with mock.patch.object(agent_skills, 'digest', side_effect=AssertionError('digest called')):
                agent_skills.bind({}, node, executable)
        self.assertEqual(node, expected_node)
        self.assertEqual(executable, expected_executable)


if __name__ == '__main__':
    unittest.main()
