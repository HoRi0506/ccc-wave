from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import agent_skills
from skill_metadata import parse


class SkillFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        ctx = patch.object(agent_skills, 'ROOT', self.root)
        ctx.start()
        self.addCleanup(ctx.stop)

    def add(self, name, trigger, body):
        file = self.root/name/'SKILL.md'
        file.parent.mkdir()
        file.write_text(f'---\nname: {name}\ndescription: Advice\ntriggers: {trigger}\n---\n'+body)
        return file

    def test_discovery_selection_removal(self):
        file = self.add('first', 'repair', 'Find cause')
        self.add('other', 'tests', '')
        self.assertEqual(set(agent_skills.catalog()), {'first','other'})
        task = dict(kind='repair', skills='auto', files=['x.py'])
        def select():
            node, clean = {}, dict(question='bug')
            agent_skills.bind(task, node, clean)
            return node, clean
        before, clean = select()
        self.assertEqual(before['skills'], ['first'])
        self.assertIn('Find cause',clean['question'])
        file.write_text(file.read_text()+' now')
        self.assertNotEqual(before['skill_digest'], select()[0]['skill_digest'])
        file.rename(self.root/'.removed')
        file.parent.rmdir()
        self.assertEqual(select()[0]['skills'], [])

    def test_reject_mismatch_duplicates_and_links(self):
        for fields in ['other\ndescription: Help\ntriggers: repair',
                       'card\ndescription: Help\ntriggers: tests tests',
                       'card\ndescription: Help\ntriggers: execute']:
            with self.assertRaises(ValueError):
                parse('name: '+fields, 'card')
        file = self.add('card','repair','approved')
        (self.root/'linked').symlink_to(file.parent)
        with self.assertRaises(ValueError):
            agent_skills.catalog()
