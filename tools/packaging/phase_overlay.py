"""Patch only the inspected Codex message-selection boundary."""

_KEY = "payload/scripts/cgo_codex.py"
_BEFORE = b" selected = _final_only(frames)"
_AFTER = (
    b" selected = getattr(__import__('sys').modules.get('response_decode'), "
    b"'select_messages', lambda frames, legacy: legacy(frames))(frames, _final_only)"
)


def apply(items):
    """Preserve entry mode and reject missing, duplicated or changed boundaries."""
    body, mode = items[_KEY]
    old_count, new_count = body.count(_BEFORE), body.count(_AFTER)
    if (old_count, new_count) == (1, 0):
        marker = _BEFORE
    elif (old_count, new_count) == (0, 1):
        marker = _AFTER
    else:
        raise ValueError("unexpected Codex message-phase boundary")
    start = body.index(marker)
    prefix = body[:start].rsplit(b"\n", 1)[-1]
    suffix = body[start + len(marker):]
    if prefix.strip(b" \t") or (suffix and not suffix.startswith((b"\n", b"\r\n"))):
        raise ValueError("unexpected Codex message-phase boundary")
    if marker == _BEFORE:
        items[_KEY] = body.replace(_BEFORE, _AFTER, 1), mode
