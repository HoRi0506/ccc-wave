"""Separate static peer judgment from post-test verification."""


def instructions(stage, lane, data, assigned):
    rule = ('Independently review the task plan, assignment, verification and feasibility. '
            'Research uses supplied sources only. Code returns candidates only.' if lane == 0
            else 'Independently challenge correctness against task and supplied evidence. '
            'Reject false claims, unsafe changes and violations of scope.')
    if lane == 0 and data.get('plan', {}).get('sources') == []:
        rule = ('Review the discovery plan before retrieval. Only explicitly listed public '
                'searches may be selected. Check feasibility and evidence boundaries.')
    if lane == 0 and assigned:
        rule += ' Assignment nodes use 1-based selected indices (1 means the first candidate).'
    if 'limitations' in data:
        rule += (' The worker limitations and proposals are in the top-level limitations array. '
                 'Selected facts use value. Check both content and limits. '
                 'Cross-lane conflicts are checked by the orchestrator after collection.')
    if stage == 'review' and 'candidate' in data and 'originals' in data and 'test_report' not in data:
        rule += (' Static code review precedes host tests. Treat done as criteria, not a claim. '
                 'Reject defects and unsupported claims, not the absence of later test receipts.')
    return rule
