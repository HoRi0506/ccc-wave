"""Extend bundled provider predicates for explicitly selected light workers."""

_PEER = 'payload/scripts/cgo_peer.py'
_USAGE = 'payload/scripts/cgo_usage.py'
_CODEX = b"model in (WORKER, 'gpt-6.2-sol')"
_CLAUDE = b'model == REVIEWER'
_MODELS = b"('gpt-6.1-sol','gpt-6.2-sol', REVIEWER)"
_CODEX_WORK = (
    b"(model == 'gpt-6.1-terra' and role.get('role') == 'work' "
    b"and role.get('provider') == 'codex' and role.get('effort') == 'high')"
)
_CLAUDE_WORK = (
    b"(model == 'claude-sonnet-5-6' and role.get('role') == 'work' "
    b"and role.get('provider') == 'claude' and role.get('effort') == 'medium')"
)


def _extend(body, before, after, count, boundary):
    if body.count(before) != count:
        raise ValueError('unexpected light worker boundary: ' + boundary)
    applied = body.count(after)
    if applied == count:
        return body
    if applied:
        raise ValueError('partial light worker boundary: ' + boundary)
    return body.replace(before, after)


def apply(items):
    """Validate mandatory boundaries before committing byte-only replacements."""
    for key in (_PEER, _USAGE):
        if key not in items:
            raise ValueError('missing light worker payload: ' + key)
    peer, peer_mode = items[_PEER]
    usage, usage_mode = items[_USAGE]
    peer = _extend(peer, _CODEX, b'(' + _CODEX + b' or ' + _CODEX_WORK + b')',
                   3, _PEER + ': codex')
    peer = _extend(peer, _CLAUDE, b'(' + _CLAUDE + b' or ' + _CLAUDE_WORK + b')',
                   1, _PEER + ': claude')
    usage = _extend(usage, _MODELS,
                    b'(' + _MODELS + b" + ('gpt-6.1-terra', 'claude-sonnet-5-6'))",
                    1, _USAGE + ': models')
    items[_PEER] = peer, peer_mode
    items[_USAGE] = usage, usage_mode
