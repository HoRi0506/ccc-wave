"""Assertion helper for runner-exit hold/release recovery checks.

All checks raise AssertionError explicitly so they remain active under -O.
Inputs are never mutated; no IO is performed.
"""

_MISSING = object()


def _fail(message):
    raise AssertionError(message)


def _require_dict(value, name):
    if not isinstance(value, dict):
        _fail("%s must be a dict" % name)


def _get(data, key, name):
    value = data.get(key, _MISSING)
    if value is _MISSING:
        _fail("%s missing mandatory key %r" % (name, key))
    return value


def _is_positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _check_before(before):
    _require_dict(before, "before")
    if _get(before, "runner", "before") != "running":
        _fail("before.runner must be 'running'")
    active = _get(before, "active", "before")
    if not isinstance(active, list) or not active:
        _fail("before.active must be a nonempty list")


def _check_common(snapshot, name):
    _require_dict(snapshot, name)
    if _get(snapshot, "state", name) != "held":
        _fail("%s.state must be 'held'" % name)
    if _get(snapshot, "reason", name) != "runner_exit":
        _fail("%s.reason must be 'runner_exit'" % name)
    if _get(snapshot, "resumed", name) is not False:
        _fail("%s.resumed must be False" % name)
    revision = _get(snapshot, "revision", name)
    if not _is_positive_int(revision):
        _fail("%s.revision must be a positive integer" % name)
    receipts = _get(snapshot, "receipts", name)
    if not isinstance(receipts, list) or not receipts:
        _fail("%s.receipts must be a nonempty list" % name)
    local_results = _get(snapshot, "local_results", name)
    if not isinstance(local_results, list):
        _fail("%s.local_results must be a list" % name)
    _get(snapshot, "children_remaining", name)


def check_hold(before, held, released):
    _check_before(before)
    _check_common(held, "held")
    _check_common(released, "released")

    if held["revision"] != released["revision"]:
        _fail("held and released revision differ")
    if held["receipts"] != released["receipts"]:
        _fail("held and released receipts differ")
    if held["local_results"] != released["local_results"]:
        _fail("held and released local_results differ")

    if held["children_remaining"] is not True:
        _fail("held.children_remaining must be True")
    if "next_run" in held:
        _fail("held must not contain next_run")

    if released["children_remaining"] is not False:
        _fail("released.children_remaining must be False")
    next_run = _get(released, "next_run", "released")
    if not isinstance(next_run, str) or not next_run.strip():
        _fail("released.next_run must be a nonblank string")
    return None
