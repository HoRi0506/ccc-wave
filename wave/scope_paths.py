"""Canonical, non-overlapping workspace selections."""
import os
import stat
from pathlib import Path

MIN_NAMES = 1
MAX_NAMES = 32
_ERROR = "invalid folder selection"


def _fail():
    raise ValueError(_ERROR)


def _components(name):
    if not isinstance(name, str) or not name or "\x00" in name:
        _fail()
    if name.startswith("/") or name.endswith("/") or "//" in name:
        _fail()
    parts = name.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            _fail()
    return parts


def _identity_chain(base, parts):
    """Return (st_dev, st_ino) for every component, rejecting links/non-dirs."""
    current = base
    chain = []
    for part in parts:
        current = os.path.join(current, part)
        try:
            info = os.lstat(current)
        except (OSError, ValueError):
            raise ValueError(_ERROR) from None
        mode = info.st_mode
        if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            _fail()
        chain.append((info.st_dev, info.st_ino))
    return chain


def _base(root):
    if not isinstance(root, Path):
        _fail()
    try:
        base = os.fspath(root)
    except (TypeError, ValueError):
        raise ValueError(_ERROR) from None
    if not base or "\x00" in base or not os.path.isabs(base):
        _fail()
    return base


def selected_paths(root, names):
    """Validate folder selections under root and return them sorted.

    Every failure raises ValueError with a generic message; the input list
    is never modified.
    """
    base = _base(root)
    if type(names) is not list:
        _fail()
    items = list(names)
    if not MIN_NAMES <= len(items) <= MAX_NAMES:
        _fail()
    for name in items:
        _components(name)
    if len(set(items)) != len(items):
        _fail()
    chains = [_identity_chain(base, _components(name)) for name in items]
    for i, own in enumerate(chains):
        target = own[-1]
        for j, other in enumerate(chains):
            if i != j and target in other:
                _fail()
    return sorted(items)
