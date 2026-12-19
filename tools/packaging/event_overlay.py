"""Overlay optional checked turn filtering at the verified observer boundary."""

_KEY = 'payload/scripts/perf_observe.py'
_BEFORE = b" turns = [e for e in events if e.get('type') == 'turn.completed']"
_AFTER = (
    b" turns = getattr(__import__('sys').modules.get('response_decode'), "
    b"'select_turns', lambda events: [e for e in events "
    b"if e.get('type') == 'turn.completed'])(events)"
)


def _full_line(body, expression):
    expected = expression.lstrip(b' ')
    return sum(line.lstrip(b' \t') == expected for line in body.splitlines()) == 1


def apply(items):
    """Replace exactly one complete line, retaining bytes, mode and other items."""
    body, mode = items[_KEY]
    before, after = body.count(_BEFORE), body.count(_AFTER)
    if before == 0 and after == 1 and _full_line(body, _AFTER):
        return
    if before != 1 or after != 0 or not _full_line(body, _BEFORE):
        raise ValueError('unexpected observer turn boundary')
    items[_KEY] = body.replace(_BEFORE, _AFTER), mode


_DIAGNOSTIC_KEY = 'payload/scripts/cgo_codex.py'
_DIAGNOSTIC_CALL = (
    b"getattr(__import__('sys').modules.get('response_decode'), "
    b"'diagnose', lambda rows, legacy: legacy(rows))"
)
_DIAGNOSTIC_LINES = tuple(
    (indent + b'code = _classify(' + rows + b')',
     indent + b'code = ' + _DIAGNOSTIC_CALL + b'(' + rows + b', _classify)')
    for indent, rows in ((b' ' * 12, b'frames'), (b' ' * 16, b'selected'))
)


def apply_diagnostics(items):
    """Patch both rejection sites atomically, rejecting missing or mixed sites."""
    if _DIAGNOSTIC_KEY not in items:
        raise ValueError('missing Codex diagnostic boundary')
    body, mode = items[_DIAGNOSTIC_KEY]
    lines = body.splitlines()
    original = all(
        body.count(before.lstrip(b' ')) == 1
        and body.count(after.lstrip(b' ')) == 0
        and lines.count(before) == 1
        for before, after in _DIAGNOSTIC_LINES
    )
    patched = all(
        body.count(before.lstrip(b' ')) == 0
        and body.count(after.lstrip(b' ')) == 1
        and lines.count(after) == 1
        for before, after in _DIAGNOSTIC_LINES
    )
    if patched:
        return
    if not original:
        raise ValueError('unexpected Codex diagnostic boundary')
    for before, after in _DIAGNOSTIC_LINES:
        body = body.replace(before, after)
    items[_DIAGNOSTIC_KEY] = body, mode
