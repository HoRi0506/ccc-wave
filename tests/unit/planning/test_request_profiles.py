'''Per-request role_overrides applied by request_profiles.apply.'''
import copy
import importlib.util
import itertools
from pathlib import Path
import sys
import unittest
from unittest import mock


def _ensure_importable(name):
    '''Put the flat module directory on sys.path unless the runner already did.'''
    if importlib.util.find_spec(name) is not None:
        return
    root = Path(__file__).resolve().parents[3]
    found = [
        path for path in root.rglob(name + '.py')
        if not any(part.startswith('.') for part in path.relative_to(root).parts)
    ]
    if len(found) != 1:
        raise ImportError('expected one %s.py under %s, found %s' % (name, root, found))
    sys.path.insert(0, str(found[0].parent))
    importlib.invalidate_caches()


_ensure_importable('request_profiles')
_ensure_importable('codex_catalog')

import request_profiles  # noqa: E402

CATALOG = {'gpt-6.2-sol': ('high', 'xhigh'), 'gpt-6.1-sol': ('high', 'xhigh')}
CLAUDE = 'claude-opus-5-6'
DEFAULTS = {
    ('codex', 'worker'): ('gpt-6.1-sol', 'high'),
    ('codex', 'reviewer'): ('gpt-6.1-sol', 'xhigh'),
    ('claude', 'worker'): (CLAUDE, 'medium'),
    ('claude', 'reviewer'): (CLAUDE, 'high'),
}
SOL = ('gpt-6.1-sol', 'gpt-6.2-sol')
POLICY = {  # role: (allowed models, allowed efforts)
    'codex_worker': (SOL, ('high', 'xhigh')),
    'codex_reviewer': (SOL, ('xhigh',)),
    'claude_worker': ((CLAUDE,), ('medium', 'high')),
    'claude_reviewer': ((CLAUDE,), ('high',)),
    'odyssey': ((CLAUDE,), ('high', 'xhigh')),
}
MODELS = SOL + (CLAUDE, 'gpt-other', 'claude-other', '')
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max', '')
VALID_OVERRIDES = (
    {'codex_reviewer': {'model': 'gpt-6.2-sol'}},
    {'claude_worker': {'effort': 'high'}},
    {'odyssey': {'effort': 'xhigh'}},
)


def expected(provider, model, effort):
    return {'provider': provider, 'model': model, 'effort': effort}


def descriptor(provider, role):
    return dict(expected(provider, *DEFAULTS[provider, role]),
                id='%s-%s' % (provider, role), role=role)


def candidate(worker, reviewer):
    return {'worker': descriptor(worker, 'worker'),
            'reviewer': descriptor(reviewer, 'reviewer')}


def profile(source):
    return {key: source[key] for key in ('provider', 'model', 'effort')}


def selected_profiles(node):
    chosen = node['candidates'][node['selected'] - 1]
    return [profile(chosen['worker']), profile(chosen['reviewer'])]


def make_state(choices=(1, 2), changes=()):
    '''Choice 1 is a Codex worker, 2 a Claude worker; changes edit descriptors.'''
    nodes = [
        {'selected': choice,
         'candidates': [candidate('codex', 'claude'), candidate('claude', 'codex')]}
        for choice in choices
    ]
    for (node, lane, role), values in dict(changes).items():
        nodes[node]['candidates'][lane][role].update(values)
    roles = tuple(selected_profiles(node) for node in nodes)
    return nodes, roles, descriptor('claude', 'reviewer')


def matching(role, nodes, odyssey):
    '''Return every descriptor an override targets, selected or not.'''
    if role == 'odyssey':
        return [odyssey]
    provider, kind = role.split('_')
    options = [option[kind] for node in nodes for option in node['candidates']]
    return [option for option in options if option['provider'] == provider]


def make_plan(**overrides):
    return {'tasks': [{}, {}], 'role_overrides': overrides}


def run(plan, catalog=CATALOG, legacy=False, **state):
    nodes, roles, odyssey = make_state(**state)
    with mock.patch('codex_catalog.available', return_value=copy.deepcopy(catalog)):
        request_profiles.apply(plan, nodes, roles, odyssey, legacy)
    return nodes, roles, odyssey


class ApplyOverridesTest(unittest.TestCase):
    def assert_applied(self, overrides, catalog=CATALOG, **state):
        '''Only matching descriptors change, in every lane; the plan never does.'''
        nodes, _, odyssey = make_state(**state)
        for role, choice in overrides.items():
            for target in matching(role, nodes, odyssey):
                target.update(choice)
        roles = tuple(selected_profiles(node) for node in nodes)
        plan = make_plan(**overrides)
        before = copy.deepcopy(plan)
        self.assertEqual(run(plan, catalog, **state), (nodes, roles, odyssey))
        self.assertEqual(plan, before)

    def test_absent_overrides_change_nothing(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                plan = {'tasks': [{}, {}]}
                self.assertEqual(run(plan, catalog=None, legacy=legacy), make_state())
                self.assertEqual(plan, {'tasks': [{}, {}]})

    def test_independent_choices_reach_only_their_roles(self):
        _, roles, odyssey = run(make_plan(
            codex_reviewer={'model': 'gpt-6.2-sol'},
            claude_worker={'effort': 'high'},
            odyssey={'effort': 'xhigh'}))
        self.assertEqual(roles, (
            [expected('codex', 'gpt-6.1-sol', 'high'), expected('claude', CLAUDE, 'high')],
            [expected('claude', CLAUDE, 'high'), expected('codex', 'gpt-6.2-sol', 'xhigh')],
        ))
        self.assertEqual(profile(odyssey), expected('claude', CLAUDE, 'xhigh'))

    def test_combined_choices_preserve_metadata_and_provider_pairs(self):
        self.assert_applied({
            'codex_worker': {'effort': 'xhigh'},
            'codex_reviewer': {'model': 'gpt-6.2-sol'},
            'claude_worker': {'effort': 'high'},
            'odyssey': {'effort': 'xhigh'},
        })

    def test_choices_do_not_leak_into_later_requests(self):
        run(make_plan(
            codex_reviewer={'model': 'gpt-6.2-sol'}, claude_worker={'effort': 'high'}))
        self.assertEqual(run({'tasks': [{}, {}]}), make_state())

    def test_every_allowed_model_and_effort(self):
        for role, (models, efforts) in POLICY.items():
            for model, effort in itertools.product(models, efforts):
                both = {'model': model, 'effort': effort}
                for choice in (both, {'model': model}, {'effort': effort}):
                    with self.subTest(role=role, choice=choice):
                        self.assert_applied({role: choice})

    def test_claude_choice_does_not_need_the_codex_catalog(self):
        self.assert_applied(
            {'claude_worker': {'model': CLAUDE, 'effort': 'high'}}, catalog=None)

    def test_unselected_candidate_is_validated_after_the_override(self):
        self.assert_applied(
            {'claude_worker': {'effort': 'high'}},
            changes={(0, 1, 'worker'): {'effort': 'low'}})


class RejectOverridesTest(unittest.TestCase):
    def assert_rejected(self, overrides, plan=None, **options):
        plan = dict(plan or {'tasks': [{}, {}]}, role_overrides=overrides)
        before = copy.deepcopy(plan)
        with self.assertRaises(ValueError) as caught:
            run(plan, **options)
        self.assertEqual(plan, before)
        return str(caught.exception)

    def assert_all_rejected(self, cases, **options):
        for overrides in cases:
            with self.subTest(overrides=overrides):
                self.assert_rejected(overrides, **options)

    def test_malformed_override_containers(self):
        self.assert_all_rejected((None, [], '', ['codex_worker'], 'codex_worker'))

    def test_malformed_choices_and_provider_switch(self):
        self.assert_rejected({'unknown_role': {'effort': 'high'}})
        choices = (
            {}, None, 'gpt-6.2-sol', {'timeout': 1}, {'effort': 'high', 'timeout': 1},
            {'model': None}, {'model': ['gpt-6.2-sol']}, {'effort': None}, {'effort': ['high']},
            {'provider': 'claude'}, {'provider': 'codex', 'model': 'gpt-6.2-sol'},
        )
        self.assert_all_rejected([{role: choice} for role in POLICY for choice in choices])

    def test_values_outside_role_policy_are_rejected_even_if_available(self):
        catalog = dict(CATALOG, **{'gpt-other': ('high', 'xhigh')})
        for role, (models, efforts) in POLICY.items():
            choices = [{'model': name} for name in MODELS if name not in models]
            choices += [{'effort': name} for name in EFFORTS if name not in efforts]
            self.assert_all_rejected([{role: choice} for choice in choices], catalog=catalog)

    def test_missing_codex_model_names_alternatives(self):
        message = self.assert_rejected(
            VALID_OVERRIDES[0], catalog={'gpt-6.1-sol': ('high', 'xhigh')})
        self.assertIn('gpt-6.1-sol', message)

    def test_explicit_codex_model_needs_catalog_support_for_its_effort(self):
        explicit = {'codex_reviewer': {'model': 'gpt-6.2-sol', 'effort': 'xhigh'}}
        for catalog in (None, {}, dict(CATALOG, **{'gpt-6.2-sol': ('high',)})):
            with self.subTest(catalog=catalog):
                self.assert_all_rejected((VALID_OVERRIDES[0], explicit), catalog=catalog)

    def test_invalid_value_in_any_candidate_is_rejected(self):
        # Neither override repairs its paired value, in matching or unrelated roles.
        cases = (
            (VALID_OVERRIDES[1], {'model': 'other-model'}),
            (VALID_OVERRIDES[2], {'effort': 'low'}),
        )
        positions = itertools.product((0, 1), (0, 1), ('worker', 'reviewer'))
        for position, (overrides, values) in itertools.product(positions, cases):
            with self.subTest(position=position, values=values):
                self.assert_rejected(overrides, changes={position: values})

    def test_override_matching_only_unselected_lanes(self):
        codex_worker = {'codex_worker': {'effort': 'xhigh'}}
        claude_reviewer = {'claude_reviewer': {'effort': 'high'}}
        self.assert_all_rejected(VALID_OVERRIDES[:2], choices=(1, 1))
        self.assert_all_rejected((codex_worker, claude_reviewer), choices=(2, 2))

    def test_legacy_plan_rejects_otherwise_valid_overrides(self):
        self.assert_all_rejected(VALID_OVERRIDES, legacy=True)

    def test_auto_tier_rejects_otherwise_valid_overrides(self):
        # The contract names the auto tier but not its location, so the assumed
        # 'tier' key is set on both the plan and its tasks.
        plan = {'tier': 'auto', 'tasks': [{'tier': 'auto'}, {'tier': 'auto'}]}
        self.assert_all_rejected(VALID_OVERRIDES, plan=plan)


if __name__ == '__main__':
    unittest.main()
