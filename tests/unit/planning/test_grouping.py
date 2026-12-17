"""The grouping preview is advisory and preserves the original assignment."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from assignment import draft
from grouping import preview


class GroupingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.tasks = []
        self.plan = dict(mode='code', root=str(self.root), level='full',
                         repair=True, tasks=self.tasks)
        for name in ('left', 'right'):
            self.add_task(name)
        for ctx in (patch.dict(os.environ, CODEX_THREAD_ID='group-test'),
                    patch('assignment.active', return_value=None)):
            ctx.start()
            self.addCleanup(ctx.stop)

    def add_task(self, name):
        filename = name + '.py'
        (self.root / filename).write_text('pass')
        self.tasks.append(dict(id=name, size='small', kind='implement', files=[filename],
                               provider='codex', question='private question', done='same test'))

    def test_advisory_only(self):
        before = copy.deepcopy(self.plan)
        assignment = draft(self.plan)
        result = preview(self.plan)
        self.assertEqual(result, dict(state='consider_grouping', pairs=[['left','right']],
                                      max_calls=11, hypothetical_max_calls=6,
                                      model_calls=0, dispatchable=False))
        self.assertNotIn('private', json.dumps(result))
        self.assertEqual(self.plan, before)
        self.assertEqual(draft(self.plan), assignment)

    def test_mixed_scopes(self):
        for change in (dict(kind='tests'), dict(size='large'), dict(provider='claude'),
                       dict(done='another test'), dict(depends_on=['left']),
                       dict(question='x' * 2001)):
            with self.subTest(change=list(change)):
                plan = copy.deepcopy(self.plan)
                plan['tasks'][1].update(change)
                self.assertEqual(preview(plan)['pairs'], [])

    def test_downstream_excluded(self):
        self.add_task('consumer')
        self.tasks[2]['depends_on'] = ['right']
        self.assertEqual(preview(self.plan)['pairs'], [])

    def test_utf8_limit_and_nonoverlap(self):
        self.plan['repair'] = False
        for name in ('third', 'fourth'):
            self.add_task(name)
        self.assertEqual(preview(self.plan)['hypothetical_max_calls'], 7)
        self.assertEqual(preview(self.plan)['pairs'], [['left','right'],['third','fourth']])
        (self.root / 'right.py').write_text('한' * 3000)
        self.assertEqual(preview(self.plan)['pairs'], [['left','third']])

    def test_invalid_plan_still_rejected(self):
        self.tasks[1]['files'] = self.tasks[0]['files']
        with self.assertRaises(ValueError):
            preview(self.plan)

    def test_avoid_stranding_two_larger_partners(self):
        for name in ('third', 'fourth'):
            self.add_task(name)
            (self.root/(name+'.py')).write_text('#' * 5300)
        before = draft(self.plan)
        result = preview(self.plan)
        self.assertEqual(result['pairs'], [['left','third'],['right','fourth']])
        self.assertEqual((result['max_calls'],result['hypothetical_max_calls']), (21,11))
        self.assertEqual(draft(self.plan), before)

    def test_different_guidance_kept_separate(self):
        self.tasks[0]['skills'] = 'auto'
        self.assertEqual(preview(self.plan)['pairs'], [])
