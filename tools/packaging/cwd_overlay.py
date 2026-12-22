"""Let the wave runtime choose the peer working directory, with the old fallback."""
import ast

KEY = 'payload/scripts/cgo_peer.py'
PARAMETERS = ['bundle', 'role', 'prompt', 'cancelled']
BEFORE = b'    with tempfile.TemporaryDirectory() as cwd:\n'
ENTER = b'    with context as cwd:\n'
AFTER = b"""    try:
        from peer_cwd import directory
    except ModuleNotFoundError as exc:
        if exc.name != 'peer_cwd':
            raise
        context = tempfile.TemporaryDirectory()
    else:
        context = directory(role)
""" + ENTER


def _matches(body, block):
    """Return the 1-based first line of every whole-line occurrence of block."""
    lines = body.splitlines(True)
    wanted = block.splitlines(True)
    return [index + 1 for index in range(len(lines))
            if lines[index:index + len(wanted)] == wanted]


def _invoke_statements(body):
    """Map starting line to node type for the direct statements of invoke."""
    try:
        tree = ast.parse(body)
    except SyntaxError as exc:
        raise ValueError('unparseable peer source') from exc
    found = [node for node in tree.body
             if isinstance(node, ast.FunctionDef) and node.name == 'invoke']
    if len(found) != 1 or [arg.arg for arg in found[0].args.args] != PARAMETERS:
        raise ValueError('unexpected peer invoke definition')
    return {node.lineno: type(node) for node in found[0].body}


def _check_patched(body):
    """Require one complete patch, directly in invoke, and no leftovers."""
    starts = _matches(body, AFTER)
    if (len(starts) != 1 or _matches(body, BEFORE) or len(_matches(body, ENTER)) != 1
            or body.count(b'peer_cwd') != AFTER.count(b'peer_cwd')):
        raise ValueError('unexpected patched peer cwd boundary')
    statements = _invoke_statements(body)
    enter = starts[0] + len(AFTER.splitlines()) - 1
    if statements.get(starts[0]) is not ast.Try or statements.get(enter) is not ast.With:
        raise ValueError('patched peer cwd boundary is outside invoke')


def _patch(body):
    """Return the patched source, or raise ValueError for any other shape."""
    if _matches(body, AFTER):
        _check_patched(body)
        return body
    starts = _matches(body, BEFORE)
    if len(starts) != 1 or b'peer_cwd' in body or _matches(body, ENTER):
        raise ValueError('unexpected peer cwd boundary')
    if _invoke_statements(body).get(starts[0]) is not ast.With:
        raise ValueError('peer cwd boundary is outside invoke')
    lines = body.splitlines(True)
    lines[starts[0] - 1] = AFTER
    updated = b''.join(lines)
    _check_patched(updated)
    return updated


def apply(items):
    """Patch the peer entry in place; items stay untouched when rejected."""
    if KEY not in items:
        raise ValueError('missing peer source: ' + KEY)
    body, mode = items[KEY]
    updated = _patch(body)
    if updated != body:
        items[KEY] = updated, mode
