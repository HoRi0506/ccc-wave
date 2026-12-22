"""Validate the ordered integration audit for one code lane."""


# Assigned-only lightweight workers and the full-strength reviewers allowed for each.
_LIGHT_REVIEWERS = {
    ('codex', 'gpt-6.1-terra', 'high'): (
        ('claude', 'claude-opus-5-6', 'high'),
    ),
    ('claude', 'claude-sonnet-5-6', 'medium'): (
        ('codex', 'gpt-6.1-sol', 'xhigh'),
        ('codex', 'gpt-6.2-sol', 'xhigh'),
    ),
}


def _light_reviewer(expected, allowed):
    """Return the first recorded reviewer if allowed, otherwise None."""
    reviewer = next((r[2:5] for r in expected if r[0] == 'review'), None)
    return reviewer if reviewer in allowed else None


def _standard_reviewer(expected, assigned):
    """Return the reviewer paired with a full-strength worker, otherwise None."""
    model = next((r[3] for r in expected if r[2]=='codex'), None)
    if model not in ('gpt-6.1-sol', 'gpt-6.2-sol'):
        return None
    claude_model = next((r[3] for r in expected if r[2]=='claude'), None)
    if claude_model not in ('claude-opus-5-5', 'claude-opus-5-6'):
        return None
    profiles = {
        ('codex', model, 'high'):
            ('claude', claude_model, 'high'),
        ('claude', claude_model, 'medium'):
            ('codex', model, 'xhigh'),
    }
    if assigned:
        profiles[('codex',model,'xhigh')] = ('claude',claude_model,'high')
        profiles[('claude',claude_model,'high')] = ('codex',model,'xhigh')
    return profiles.get(expected[0][2:5])


def audit(expected, observed, *, assigned=False):
    """Return whether both lists exactly match an allowed canonical sequence."""
    for rows in (expected, observed):
        if not isinstance(rows, list):
            return False
        for row in rows:
            if not isinstance(row, tuple) or len(row) != 6:
                return False
            if type(row[1]) is not int:
                return False
            if not all(isinstance(row[i], str) for i in (0, 2, 3, 4, 5)):
                return False

    if expected != observed or len(expected) not in (3, 4, 5):
        return False

    worker = expected[0][2:5]
    allowed = _LIGHT_REVIEWERS.get(worker) if assigned else None
    if allowed is not None:
        reviewer = _light_reviewer(expected, allowed)
    else:
        reviewer = _standard_reviewer(expected, assigned)
    if reviewer is None:
        return False

    if len(expected) == 3:
        pattern = (
            ('work', 0, 'verified'),
            ('review', 0, 'verified'),
            ('final', 0, 'verified'),
        )
    elif len(expected) == 4:
        pattern = (
            ('work', 0, 'failed'),
            ('work', 1, 'verified'),
            ('review', 1, 'verified'),
            ('final', 1, 'verified'),
        )
    else:
        pattern = (
            ('work', 0, 'verified'),
            ('review', 0, 'revise'),
            ('work', 1, 'verified'),
            ('review', 1, 'verified'),
            ('final', 1, 'verified'),
        )

    for row, (stage, turn, status) in zip(expected, pattern):
        if (row[0], row[1], row[5]) != (stage, turn, status):
            return False
        if row[2:5] != (worker if stage == 'work' else reviewer):
            return False
    return True


def matches_attempts(rows, lane, observed):
    """Compare receipt-backed attempts to local dashboard rows before integration.

    Final reviews share a global integration turn, so only compare lane-local stages.
    """
    actual = []
    for stage, number, turn, status, model, effort in rows:
        if stage in ('work','review') and number == lane:
            if type(number) is not int or type(turn) is not int:
                return False
            actual.append((stage,turn,status,model,effort))
    labels = {'codex':'sol','claude':'opus'}
    expected = [(stage,turn,status,labels[provider],effort)
                for stage,turn,provider,_,effort,status in observed]
    return actual == expected
