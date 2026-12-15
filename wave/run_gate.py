"""Check the final receipt before making a backup."""

import re

_HEX64 = re.compile(r"[0-9a-f]{64}")


def _is_hex64(value):
    return type(value) is str and _HEX64.fullmatch(value) is not None


def _exact(record, expected):
    if type(record) is not dict:
        return False
    if set(record.keys()) != set(expected.keys()):
        return False
    for key, want in expected.items():
        got = record[key]
        if type(got) is not str or got != want:
            return False
    return True


def eligible(receipt, delivery, head, result):
    """Return True only for a verified receipt and confirmed delivery.

    head and result must be strings of exactly 64 lowercase hex digits.
    receipt must equal {head, result, status: "verified"} exactly and
    delivery must equal {head, result, delivery: "confirmed"} exactly.
    Any extra, missing, mistyped or mismatched field yields False.
    """
    if not _is_hex64(head) or not _is_hex64(result):
        return False
    if not _exact(receipt, {"head": head, "result": result, "status": "verified"}):
        return False
    if not _exact(delivery, {"head": head, "result": result, "delivery": "confirmed"}):
        return False
    return True
