"""CCC orchestrator display advice; never authorizes recovery actions."""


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


def match_target(items, token):
    """Return the unique interrupted match's index as display advice only."""
    if type(items) is not list or not _valid_token(token):
        return None

    matched_index = None
    matched_interrupted = False
    for index, item in enumerate(items):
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

    return matched_index if matched_interrupted else None
