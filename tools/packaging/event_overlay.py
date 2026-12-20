"""Overlay optional checked turn filtering at the verified observer boundary."""

_KEY = 'payload/scripts/perf_observe.py'
_BEFORE = b" turns = [e for e in events if e.get('type') == 'turn.completed']"
_AFTER = (
    b" turns = getattr(__import__('sys').modules.get('response_decode'), "
    b"'select_turns', lambda events: [e for e in events "
    b"if e.get('type') == 'turn.completed'])(events)"
)
_OBSERVED_AFTER = _AFTER.replace(b"'select_turns'", b"'select_observed_turns'")


def _full_line(body, expression):
    expected = expression.lstrip(b' ')
    return sum(line.lstrip(b' \t') == expected for line in body.splitlines()) == 1


def apply(items):
    """Upgrade exactly one complete boundary, retaining bytes and mode."""
    body, mode = items[_KEY]
    forms = (_BEFORE, _AFTER, _OBSERVED_AFTER)
    counts = tuple(body.count(expression.lstrip(b' ')) for expression in forms)
    if sum(counts) != 1:
        raise ValueError('unexpected observer turn boundary')
    boundary = forms[counts.index(1)]
    if not _full_line(body, boundary):
        raise ValueError('unexpected observer turn boundary')
    if boundary == _OBSERVED_AFTER:
        return
    items[_KEY] = body.replace(
        boundary.lstrip(b' '), _OBSERVED_AFTER.lstrip(b' '),
    ), mode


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
