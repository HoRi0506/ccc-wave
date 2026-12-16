"""Validate a private archive index."""

import re


_KEY_PATTERN = re.compile(r"(?:[a-z][a-z0-9_-]{0,62}\.json|sessions/[0-9a-f]{64})")
_DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}")


def valid(index) -> bool:
    """Return whether a decoded JSON value is a valid archive index."""
    if not isinstance(index, dict) or not 1 <= len(index) <= 512:
        return False
    for key, value in index.items():
        if not isinstance(key, str) or not isinstance(value, str):
            return False
        if _KEY_PATTERN.fullmatch(key) is None:
            return False
        if _DIGEST_PATTERN.fullmatch(value) is None:
            return False
    return True
