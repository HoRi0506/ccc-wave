"""Patch verified response decoding sites without importing the wave runtime."""

_SINGLE = (
    b"getattr(__import__('sys').modules.get('response_decode'), "
    b"'decode', lambda raw, decoder: decoder(raw))(raw, decode)"
)
_LINES = (
    b"getattr(__import__('sys').modules.get('response_decode'), "
    b"'decode', lambda raw, decoder, lines=False: "
    b"[decoder(line) for line in raw.splitlines()] if lines else decoder(raw))"
    b"(raw, decode, lines=True)"
)
_SITES = (
    ('perf_observe', (
        (b'[decode(line) for line in raw.splitlines()]', _LINES),
        (b"usage = decode(raw)['usage']", b'usage = ' + _SINGLE + b"['usage']"),
    )),
    ('cgo_codex', (
        (b'[decode(line) for line in raw.splitlines()]', _LINES),
    )),
    ('cgo_peer', (
        (b'event = decode(raw)', b'event = ' + _SINGLE),
    )),
    ('odyssey_host', (
        (b'event = decode(raw)', b'event = ' + _SINGLE),
    )),
)


def apply(items):
    """Preserve modes and reject missing, duplicate or mixed patch boundaries."""
    updates = {}
    for name, sites in _SITES:
        path = 'payload/scripts/' + name + '.py'
        body, mode = items[path]
        for before, after in sites:
            original, patched = body.count(before), body.count(after)
            if original == 0 and patched == 1:
                continue
            if original != 1 or patched != 0:
                raise ValueError('unexpected response decode boundary: ' + path)
            body = body.replace(before, after)
        updates[path] = body, mode
    items.update(updates)
