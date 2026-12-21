"""CCC orchestrator display advice; never authorizes recovery actions."""

try:
    from native_metrics import call as _native_call
except Exception:
    # Native acceleration is optional, including when its import fails.
    _native_call = None


def _valid_token(token):
    """Check the exact token format and canonical revision range."""
    if type(token) is not str or not 18 <= len(token) <= 20:
        return False
    if token[16] != ':':
        return False
    if any(character not in '0123456789abcdef' for character in token[:16]):
        return False
    revision = token[17:]
    if revision[0] == '0':
        return False
    if any(character not in '0123456789' for character in revision):
        return False
    return 1 <= int(revision) <= 255


def _interrupt_position(n, mask):
    """Validate native display advice, falling back on the collected mask."""
    result = None
    if _native_call is not None:
        try:
            result = _native_call('ccc_interrupt', n, mask)
        except Exception:
            # Optional native failures use the same mask without replaying items.
            result = None
    if type(result) is int:
        if result == 0 and mask == 0:
            return result
        if 1 <= result <= n and mask == 1 << (result - 1):
            return result
    return mask.bit_length() if mask and (mask & (mask - 1)) == 0 else 0


def match_target(items, token):
    """Return the unique interrupted match's index as display advice only."""
    if type(items) is not list or not _valid_token(token):
        return None

    n = len(items)
    use_native = 1 <= n <= 8
    observed = 0
    mask = 0
    matched_index = None
    matched_interrupted = False
    for index, item in enumerate(items):
        observed = index + 1
        if type(item) is not dict:
            return None
        state = item.get('state')
        item_token = item.get('token')
        if type(state) is not str or state not in ('active', 'interrupted'):
            return None
        if not _valid_token(item_token):
            return None
        if item_token == token:
            if matched_index is not None:
                return None
            matched_index = index
            matched_interrupted = state == 'interrupted'
            if use_native and index < n:
                mask |= 1 << index

    # Key comparisons can mutate this exact list. Preserve the original loop's
    # observed index whenever its traversal no longer fits the initial bounds.
    if use_native and observed == n and len(items) == n:
        position = _interrupt_position(n, mask)
        return position - 1 if position and matched_interrupted else None
    return matched_index if matched_interrupted else None
