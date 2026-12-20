"""Immutable pins and strict preflight validation for historical metrics builds."""

import re
from typing import NamedTuple


class Baseline(NamedTuple):
    commit: str
    version: int
    has_diagnostic: bool
    has_boundary: bool
    has_body: bool
    has_thread: bool


_PINNED_BASELINES = (
    Baseline(
        "646d8d10fb294e0ada9ff27715e7ef92b5a37136",
        1, True, True, False, False,
    ),
    Baseline(
        "86c38ba08b05371cf9fdace22cdc5e6512959308",
        1, True, True, True, False,
    ),
)
BASELINES = _PINNED_BASELINES


def validate_baselines(baselines):
    """Return an immutable snapshot, rejecting anything outside the two pins."""
    if not isinstance(baselines, (list, tuple)):
        raise ValueError("Metrics baselines must be a nonempty list or tuple")
    records = tuple(baselines)
    if not records:
        raise ValueError("Metrics baselines must not be empty")
    if len(records) != 2:
        raise ValueError("Exactly two metrics baselines are required")
    commits = set()
    profiles = set()
    for record in records:
        if type(record) is not Baseline:
            raise ValueError("Each metrics baseline must be a Baseline record")
        if type(record.commit) is not str or re.fullmatch(r"[0-9a-f]{40}", record.commit) is None:
            raise ValueError("Baseline commits must be lowercase 40-character hex strings")
        flags = (
            record.has_diagnostic, record.has_boundary,
            record.has_body, record.has_thread,
        )
        if any(type(flag) is not bool for flag in flags):
            raise ValueError("Baseline capability flags must be exact bool values")
        if type(record.version) is not int or record.version != 1:
            raise ValueError("Baseline versions must be the integer 1")
        if record.commit in commits:
            raise ValueError("Baseline commits must be distinct")
        commits.add(record.commit)
        profiles.add((record.version,) + flags)
    if profiles != {
        (1, True, True, False, False),
        (1, True, True, True, False),
    }:
        raise ValueError("Exactly one of each expected capability profile is required")
    expected = {record.commit: record for record in _PINNED_BASELINES}
    if {record.commit: record for record in records} != expected:
        raise ValueError("Baseline commits and capability profiles must match the fixed pins")
    return records
