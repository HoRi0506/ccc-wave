"""CCC orchestrator display advice; never authorizes recovery actions."""
import re

from recovery_choice import sole_index

try:
    from native_metrics import call as _native_call
except Exception:
    # Native acceleration is optional, including when its import fails.
    _native_call = None

# Use only with fullmatch, which rejects a trailing newline. Revision is 1..255.
_TOKEN = re.compile(r'[0-9a-f]{16}:(?:[1-9][0-9]?|1[0-9]{2}|2[0-4][0-9]|25[0-5])')


def _valid_token(token):
    """Check the exact token format and canonical revision range."""
    return type(token) is str and _TOKEN.fullmatch(token) is not None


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
        # Native missing, failed or disagreeing: use the mask without replaying items.
        matched_index = sole_index(_native_call, n, mask)
    return matched_index if matched_interrupted else None
