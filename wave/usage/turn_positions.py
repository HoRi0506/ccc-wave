"""Independently check optional native turn selections before using positions."""

import itertools


_SLOT_BITS = 14
_SLOT_MASK = (1 << _SLOT_BITS) - 1
_MANY = 1 << 56


def select_positions(events, packed, result):
    """Validate every occupied slot, unused bits and the exact overflow sentinel."""
    if type(result) is not int:
        return None
    count = packed.count(1)
    if count > 4:
        if result != _MANY:
            return None
        return list(itertools.compress(events, packed))
    if result < 0 or result >> (count * _SLOT_BITS):
        return None
    selected = []
    start = 0
    for slot in range(count):
        found = packed.find(b'\x01', start)
        position = (result >> (slot * _SLOT_BITS)) & _SLOT_MASK
        if found < 0 or position != found + 1:
            return None
        selected.append(events[found])
        start = found + 1
    return selected


def select_index(events, packed, result):
    """Retain the original index export's independent result checks."""
    if type(result) is not int:
        return None
    first = packed.find(b'\x01')
    multiple = first >= 0 and packed.find(b'\x01', first + 1) >= 0
    if result == 0:
        if first < 0:
            return []
        if multiple:
            return list(itertools.compress(events, packed))
        return None
    if not 1 <= result <= len(packed):
        return None
    if multiple or first != result - 1:
        return None
    return [events[result - 1]]
