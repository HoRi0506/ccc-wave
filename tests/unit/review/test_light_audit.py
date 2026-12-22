"""Check assigned lightweight workers and their full-strength reviewers."""

import unittest

from lane_audit import audit, matches_attempts


TERRA = ('codex', 'gpt-6.1-terra', 'high')
SONNET = ('claude', 'claude-sonnet-5-6', 'medium')
OPUS = ('claude', 'claude-opus-5-6', 'high')
SOL_1 = ('codex', 'gpt-6.1-sol', 'xhigh')
SOL_2 = ('codex', 'gpt-6.2-sol', 'xhigh')

LIGHT_PAIRS = ((TERRA, OPUS), (SONNET, SOL_1), (SONNET, SOL_2))

HISTORIES = {
    'direct': (
        ('work', 0, 'verified'),
        ('review', 0, 'verified'),
        ('final', 0, 'verified'),
    ),
    'retry': (
        ('work', 0, 'failed'),
        ('work', 1, 'verified'),
        ('review', 1, 'verified'),
        ('final', 1, 'verified'),
    ),
    'repair': (
        ('work', 0, 'verified'),
        ('review', 0, 'revise'),
        ('work', 1, 'verified'),
        ('review', 1, 'verified'),
        ('final', 1, 'verified'),
    ),
}


def history(worker, reviewer, kind='direct'):
    return [
        (stage, turn) + (worker if stage == 'work' else reviewer) + (status,)
        for stage, turn, status in HISTORIES[kind]
    ]


def replace_profile(rows, index, profile):
    changed = list(rows)
    row = changed[index]
    changed[index] = row[:2] + profile + row[5:]
    return changed


class LightAuditTest(unittest.TestCase):
    def accepts(self, rows, assigned=True):
        return audit(rows, list(rows), assigned=assigned)

    def test_light_pairs_are_valid_only_when_assigned(self):
        for worker, reviewer in LIGHT_PAIRS:
            for kind in HISTORIES:
                with self.subTest(worker=worker, reviewer=reviewer, kind=kind):
                    rows = history(worker, reviewer, kind)
                    self.assertIs(self.accepts(rows), True)
                    self.assertIs(self.accepts(rows, assigned=False), False)
                    self.assertIs(audit(rows, list(rows)), False)

    def test_invalid_profiles_are_rejected(self):
        cases = (
            # Unlisted worker efforts and models.
            (('codex', 'gpt-6.1-terra', 'medium'), OPUS),
            (('codex', 'gpt-6.1-terra', 'xhigh'), OPUS),
            (('codex', 'gpt-6.2-terra', 'high'), OPUS),
            (('claude', 'claude-sonnet-5-6', 'high'), SOL_1),
            (('claude', 'claude-sonnet-5-5', 'medium'), SOL_1),
            # Provider and model family disagree.
            (('claude', 'gpt-6.1-terra', 'high'), OPUS),
            (('codex', 'claude-sonnet-5-6', 'medium'), SOL_1),
            # Unlisted reviewer efforts and models.
            (TERRA, ('claude', 'claude-opus-5-5', 'high')),
            (TERRA, ('claude', 'claude-opus-5-6', 'medium')),
            (SONNET, ('codex', 'gpt-6.1-sol', 'high')),
            (SONNET, ('codex', 'gpt-6.3-sol', 'xhigh')),
            # Same-provider review.
            (TERRA, SOL_1),
            (SONNET, OPUS),
        )
        for worker, reviewer in cases:
            for kind in HISTORIES:
                with self.subTest(worker=worker, reviewer=reviewer, kind=kind):
                    self.assertIs(
                        self.accepts(history(worker, reviewer, kind)), False)

    def test_lightweight_reviewers_are_rejected(self):
        workers = (
            TERRA,
            SONNET,
            ('codex', 'gpt-6.1-sol', 'high'),
            SOL_2,
            ('claude', 'claude-opus-5-6', 'medium'),
            OPUS,
        )
        reviewers = (
            TERRA,
            SONNET,
            ('codex', 'gpt-6.1-terra', 'xhigh'),
            ('claude', 'claude-sonnet-5-6', 'high'),
        )
        for worker in workers:
            for reviewer in reviewers:
                for assigned in (False, True):
                    with self.subTest(
                            worker=worker, reviewer=reviewer, assigned=assigned):
                        self.assertIs(
                            self.accepts(history(worker, reviewer), assigned),
                            False)

    def test_mixed_worker_history_is_rejected(self):
        cases = (
            (TERRA, OPUS, ('codex', 'gpt-6.1-sol', 'high')),
            (SONNET, SOL_1, ('claude', 'claude-opus-5-6', 'medium')),
        )
        for light, reviewer, standard in cases:
            for kind, second_work in (('retry', 1), ('repair', 2)):
                with self.subTest(light=light, kind=kind):
                    upgraded = replace_profile(
                        history(light, reviewer, kind), second_work, standard)
                    downgraded = replace_profile(
                        history(standard, reviewer, kind), second_work, light)
                    self.assertIs(self.accepts(upgraded), False)
                    self.assertIs(self.accepts(downgraded), False)

    def test_reviewer_must_stay_the_same(self):
        for kind in HISTORIES:
            rows = history(SONNET, SOL_1, kind)
            for index, row in enumerate(rows):
                if row[0] == 'work':
                    continue
                for other in (SOL_2, TERRA):
                    with self.subTest(kind=kind, index=index, other=other):
                        self.assertIs(
                            self.accepts(replace_profile(rows, index, other)),
                            False)

    def test_malformed_light_histories_are_rejected(self):
        for worker, reviewer in LIGHT_PAIRS:
            rows = history(worker, reviewer, 'repair')
            direct = history(worker, reviewer)
            cases = {
                'truncated': rows[:-1],
                'reordered': [rows[1], rows[0]] + rows[2:],
                'no review': [direct[0], direct[2], direct[2]],
                'wrong status': rows[:1] + [rows[1][:5] + ('verified',)] + rows[2:],
                'wrong turn': direct[:2] + [('final', 1) + direct[2][2:]],
                'boolean turn': [('work', False) + direct[0][2:]] + direct[1:],
            }
            for name, changed in cases.items():
                with self.subTest(worker=worker, reviewer=reviewer, case=name):
                    self.assertIs(self.accepts(changed), False)

    def test_observed_must_match_expected(self):
        self.assertIs(
            audit(history(SONNET, SOL_1), history(SONNET, SOL_2), assigned=True),
            False)

    def test_standard_profiles_are_unchanged(self):
        cases = (
            (('codex', 'gpt-6.1-sol', 'high'), OPUS, True),
            (('claude', 'claude-opus-5-5', 'medium'), SOL_2, True),
            (SOL_1, ('claude', 'claude-opus-5-5', 'high'), False),
            (OPUS, SOL_2, False),
        )
        for worker, reviewer, unassigned in cases:
            for kind in HISTORIES:
                with self.subTest(worker=worker, reviewer=reviewer, kind=kind):
                    rows = history(worker, reviewer, kind)
                    self.assertIs(self.accepts(rows), True)
                    self.assertIs(
                        self.accepts(rows, assigned=False), unassigned)


class LightAttemptsTest(unittest.TestCase):
    def test_light_models_keep_provider_wire_labels(self):
        labels = {'codex': 'sol', 'claude': 'opus'}
        for worker, reviewer in LIGHT_PAIRS:
            for kind in HISTORIES:
                with self.subTest(worker=worker, reviewer=reviewer, kind=kind):
                    observed = [
                        row for row in history(worker, reviewer, kind)
                        if row[0] != 'final'
                    ]
                    rows = [
                        (stage, 2, turn, status, labels[provider], effort)
                        for stage, turn, provider, _, effort, status in observed
                    ]
                    self.assertIs(matches_attempts(rows, 2, observed), True)
                    first = rows[0]
                    for label in ('terra', 'sonnet', worker[1]):
                        changed = [first[:4] + (label,) + first[5:]] + rows[1:]
                        self.assertIs(
                            matches_attempts(changed, 2, observed), False)


if __name__ == '__main__':
    unittest.main()
