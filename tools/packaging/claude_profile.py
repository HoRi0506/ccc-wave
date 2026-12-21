"""Apply the required Claude model profile to exact bundle members."""


_PATCHES = (
    ('payload/examples/managed_repair/transport.py',
     b"REVIEWER = 'claude-opus-5-5'",
     b"REVIEWER = 'claude-opus-5-6'"),
    ('payload/scripts/cgo_live.py',
     b"'claude-opus-5-5': 'opus'",
     b"'claude-opus-5-5': 'opus', 'claude-opus-5-6': 'opus'"),
    ('payload/scripts/ccc_diagnostics.py',
     b"'gpt-6.1-sol','gpt-6.2-sol','claude-opus-5-5'",
     b"'gpt-6.1-sol','gpt-6.2-sol','claude-opus-5-5','claude-opus-5-6'"),
    ('diagnostics.py',
     b"'gpt-6.1-sol','claude-opus-5-5'",
     b"'gpt-6.1-sol','claude-opus-5-5','claude-opus-5-6'"),
)


def apply(items):
    updates = {}
    for key, before, after in _PATCHES:
        data, mode = items[key]
        after_count = data.count(after)
        if after_count > 1 or data.count(b"'claude-opus-5-6'") != after_count:
            raise ValueError('unexpected Claude profile: ' + key)
        if after_count == 1:
            if before in data.replace(after, b'', 1):
                raise ValueError('unexpected Claude profile: ' + key)
            updated = data
        else:
            if data.count(before) != 1:
                raise ValueError('unexpected Claude profile: ' + key)
            updated = data.replace(before, after, 1)
        updates[key] = updated, mode
    items.update(updates)
