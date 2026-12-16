"""CCC archive snapshot identity verification."""

import hashlib


def verify(raw, expected, unpack, identify):
    """Check snapshot identity and return a checksum, which is not authentication."""
    checksum = hashlib.sha256(raw).hexdigest()
    files = unpack(raw, checksum)
    if identify(files) != expected:
        raise ValueError("Snapshot ID does not match the expected original snapshot ID")
    return checksum
