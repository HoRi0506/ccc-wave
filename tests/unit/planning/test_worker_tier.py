import copy
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import assignment
import worker_tier

TERRA = 'gpt-6.1-terra'
CATALOG = {'gpt-6.1-sol': ('medium', 'high'), TERRA: ('medium', 'high')}


class WorkerTierTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # Default guard: no test may reach the catalog in the actual home.
        guard = patch('codex_catalog.available', return_value=None)
        guard.start()
        self.addCleanup(guard.stop)
        self.root = Path(temporary.name)
        (self.root / 'a.py').write_bytes(b'x\n')
        self.task = dict(id='local', kind='implement', size='small',
                         files=['a.py'], question='local edit', tier='auto',
                         done='edit complete')
        self.policy = {
            'small': 'codex', 'large': 'codex',
            'codex': dict(provider='codex', model='gpt-6.1-sol', effort='high'),
            'claude': dict(provider='claude', model='claude-opus-5-6', effort='medium'),
        }

    def state(self, provider='codex', selected=1):
        opposite = 'claude' if provider == 'codex' else 'codex'
        reviewer = dict(id='reviewer', role='reviewer', provider=opposite,
                        model='review', effort='medium')
        candidates = [dict(worker=dict(self.policy[provider], id='worker'+str(i),
                                       role='worker'), reviewer=dict(reviewer))
                      for i in range(2)]
        nodes = [dict(candidates=candidates, selected=selected, reason='policy')]
        return nodes, [[self.policy[provider], dict(reviewer)]]

    def route(self, task=None, provider='codex', selected=1, catalog=CATALOG):
        nodes, roles = self.state(provider, selected)
        with patch('codex_catalog.available', return_value=catalog):
            worker_tier.apply([self.task if task is None else task], nodes,
                              roles, self.root)
        return nodes, roles

    def test_selected_worker_and_fresh_profile_only(self):
        for provider, target in (('codex', 'gpt-6.1-terra'),
                                 ('claude', 'claude-sonnet-5-6')):
            for selected in (1, 2):
                with self.subTest(provider=provider, selected=selected):
                    nodes, roles = self.state(provider, selected)
                    before, policy = copy.deepcopy(nodes), copy.deepcopy(self.policy)
                    reviewer = roles[0][1]
                    with patch('codex_catalog.available', return_value=CATALOG) as catalog:
                        worker_tier.apply([self.task], nodes, roles, self.root)
                    self.assertEqual(nodes[0]['candidates'][selected-1]['worker']['model'], target)
                    self.assertEqual(roles[0][0]['model'], target)
                    self.assertIsNot(roles[0][0], self.policy[provider])
                    self.assertIs(roles[0][1], reviewer)
                    self.assertEqual(nodes[0]['candidates'][selected-1]['reviewer'], reviewer)
                    self.assertEqual(nodes[0]['candidates'][2-selected], before[0]['candidates'][2-selected])
                    self.assertEqual(self.policy, policy)
                    self.assertIn('auto tier', nodes[0]['reason'])
                    self.assertEqual(catalog.call_count, int(provider == 'codex'))

    def test_opt_in_and_legacy_validation(self):
        for tier in ('auto', 'standard'):
            worker_tier.validate([dict(self.task, tier=tier)])
            with self.assertRaisesRegex(ValueError, 'v3'):
                worker_tier.validate([dict(self.task, tier=tier)], legacy=True)
        for tier in (None, '', 'light', True, 1, [], {}):
            with self.subTest(tier=tier), self.assertRaisesRegex(ValueError, 'tier'):
                worker_tier.validate([dict(self.task, tier=tier)])
        absent = {key: value for key, value in self.task.items() if key != 'tier'}
        worker_tier.validate([absent], legacy=True)
        for task in (absent, dict(self.task, tier='standard')):
            nodes, roles = self.route(task)
            self.assertEqual(roles[0][0], self.policy['codex'])
            self.assertEqual(nodes[0]['reason'], 'policy')

    def test_eligibility_boundaries(self):
        (self.root / 'empty.py').write_bytes(b'')
        (self.root / 'directory').mkdir()
        cases = [dict(size='large'), dict(kind='review'), dict(files=[]),
                 dict(files=['a.py']*3), dict(files=['a.py', './a.py']),
                 dict(files=['missing.py']), dict(files=['empty.py']),
                 dict(files=['directory']), dict(files='a.py'), dict(files=[1]),
                 dict(depends_on=['prior']), dict(create=['new.py']),
                 dict(tests=['pytest']), dict(context=['a.py']),
                 dict(reviewed_inputs=['a.py']), dict(read_only=['a.py'])]
        for changes in cases:
            with self.subTest(changes=changes):
                nodes, roles = self.route(dict(self.task, **changes))
                self.assertEqual(roles[0][0]['model'], 'gpt-6.1-sol')
                self.assertEqual(nodes[0]['reason'], 'policy')
        for kind in ('implement', 'tests'):
            _, roles = self.route(dict(self.task, kind=kind))
            self.assertEqual(roles[0][0]['model'], 'gpt-6.1-terra')

    def test_combined_byte_limit_one_and_two_files(self):
        for count in (1, 2):
            task = dict(self.task, files=['a.py', 'b.py'][:count], question='é')
            encoded = worker_tier.encode(task)
            overhead = len(encoded.encode('utf-8') if isinstance(encoded, str) else encoded)
            (self.root / 'b.py').write_bytes(b'x')
            size = 12288 - overhead - (count-1)
            (self.root / 'a.py').write_bytes(b'x' * size)
            self.assertEqual(self.route(task)[1][0][0]['model'], 'gpt-6.1-terra')
            (self.root / 'a.py').write_bytes(b'x' * (size+1))
            self.assertEqual(self.route(task)[1][0][0]['model'], 'gpt-6.1-sol')
        self.assertEqual(self.route(dict(self.task, question='x'*12289))[1][0][0]['model'], 'gpt-6.1-sol')

    def test_profile_not_exact(self):
        for change in (dict(model='other'), dict(effort='low')):
            nodes, roles = self.state()
            nodes[0]['candidates'][0]['worker'].update(change)
            before = copy.deepcopy((nodes, roles))
            with patch('codex_catalog.available', return_value=CATALOG):
                worker_tier.apply([self.task], nodes, roles, self.root)
            self.assertEqual((nodes, roles), before)
        nodes, roles = self.state()
        roles[0][0] = dict(roles[0][0], model='other')
        before = copy.deepcopy((nodes, roles))
        with patch('codex_catalog.available', return_value=CATALOG):
            worker_tier.apply([self.task], nodes, roles, self.root)
        self.assertEqual((nodes, roles), before)

    def test_catalog_exact_selection_and_fallback(self):
        for efforts in (('high',), ('medium', 'high'), ('high', 'xhigh')):
            with self.subTest(efforts=efforts):
                _, roles = self.route(catalog={TERRA: efforts})
                self.assertEqual(roles[0][0]['model'], TERRA)
        catalogs = [None, {}, {(TERRA, 'high')}, [(TERRA, 'high')], TERRA,
                    [dict(model=TERRA, reasoning_effort='high')],
                    {'gpt-6.1-sol': ('high',)}, {TERRA + '-mini': ('high',)}]
        catalogs += [{TERRA: efforts} for efforts in (
            None, 'high', ['high'], {'high'}, {'high': True}, (), ('medium',),
            ('xhigh',), ('HIGH',), ('high', 1), (None, 'high'), (('high',),))]
        for catalog in catalogs:
            with self.subTest(catalog=catalog):
                self.assertEqual(self.route(catalog=catalog), self.state())

    def test_catalog_exception_falls_back_but_source_error_raises(self):
        nodes, roles = self.state()
        with patch('codex_catalog.available', side_effect=RuntimeError('broken')):
            with self.assertLogs('worker_tier', 'WARNING') as logs:
                worker_tier.apply([self.task], nodes, roles, self.root)
        self.assertIn('broken', logs.output[0])
        self.assertEqual((nodes, roles), self.state())
        with patch.object(Path, 'open', side_effect=PermissionError('source')):
            with self.assertRaises(PermissionError):
                worker_tier.apply([self.task], nodes, roles, self.root)

    def compile(self, task, legacy=False, resized=None):
        def describe(name, provider):
            return dict(id=name, role='reviewer' if name == 'reviewer' else 'worker',
                        provider=provider, model='review', effort='medium')

        def prepare(clean, assigned=False):
            return [[dict(self.policy['codex']),
                     dict(provider='claude', model='review', effort='medium')]], {'a.py': 'x\n'}

        with ExitStack() as stack:
            values = {
                'assignment.session': 'conversation', 'assignment.active': {},
                'assignment.allowed': None, 'worker_policy.read': self.policy,
                'worker_policy.select_rank': 1,
                'assignment.rank': [('worker', 'codex', 'reviewer')],
                'assignment.instructions': '', 'assignment.catalog': [],
                'agent_skills.bind': None, 'flow.budget': 5,
                'codex_catalog.available': CATALOG,
                'workload_hint.resize': [task] if resized is None else resized,
            }
            for name, value in values.items():
                stack.enter_context(patch(name, return_value=value))
            stack.enter_context(patch('assignment.describe', side_effect=describe))
            stack.enter_context(patch('assignment.prepare', side_effect=prepare))
            return assignment.compile_plan(dict(mode='code', root=str(self.root),
                                                tasks=[task]), legacy=legacy)

    def test_compile_auto_standard_absent_and_legacy(self):
        absent = {key: value for key, value in self.task.items() if key != 'tier'}
        for task, legacy, expected in ((self.task, False, 'gpt-6.1-terra'),
                                      (dict(self.task, tier='standard'), False, 'gpt-6.1-sol'),
                                      (absent, False, 'gpt-6.1-sol'),
                                      (absent, True, 'gpt-6.1-sol')):
            result, clean, roles, _ = self.compile(task, legacy)
            node = result['table']['nodes'][0]
            self.assertEqual(node['candidates'][0]['worker']['model'], expected)
            self.assertEqual(roles[0][0]['model'], expected)
            self.assertNotIn('tier', clean['tasks'][0])
            self.assertEqual(result['table']['policy'], self.policy)
        for tier in ('auto', 'standard'):
            with self.assertRaisesRegex(ValueError, 'v3'):
                self.compile(dict(self.task, tier=tier), legacy=True)

    def test_compile_uses_resized_tasks(self):
        for initial, final, expected in (('small', 'large', 'gpt-6.1-sol'),
                                         ('large', 'small', 'gpt-6.1-terra')):
            task = dict(self.task, size=initial)
            result, _, roles, _ = self.compile(task, resized=[dict(task, size=final)])
            self.assertEqual(result['table']['nodes'][0]['size'], final)
            self.assertEqual(roles[0][0]['model'], expected)

    def test_compile_preserves_strict_profile_checks(self):
        for index in (0, 1):
            def corrupt(tasks, nodes, roles, root):
                roles[0][index] = dict(roles[0][index], model='mismatch')
            with patch('worker_tier.apply', side_effect=corrupt):
                with self.assertRaisesRegex(ValueError, 'profile mismatch'):
                    self.compile(self.task)
