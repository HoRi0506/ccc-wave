"""Validate the ordered integration audit for one code lane."""


def audit(expected, observed):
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

    if expected != observed or len(expected) not in (3, 5):
        return False

    profiles = {
        ('codex', 'gpt-6.1-sol', 'high'):
            ('claude', 'claude-opus-5-5', 'high'),
        ('claude', 'claude-opus-5-5', 'medium'):
            ('codex', 'gpt-6.1-sol', 'xhigh'),
    }
    worker = expected[0][2:5]
    reviewer = profiles.get(worker)
    if reviewer is None:
        return False

    if len(expected) == 3:
        pattern = (
            ('work', 0, 'verified'),
            ('review', 0, 'verified'),
            ('final', 0, 'verified'),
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
