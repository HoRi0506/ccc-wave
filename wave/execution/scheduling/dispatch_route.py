"""CCC orchestrator decision support."""

try:
    from native_metrics import call as _native_call
except Exception:
    _native_call = None

_ROUTE_CODES = {1: "go", 2: "watch-go"}


def _python_route(revision, lanes, workbench):
    if revision == 1 and lanes >= 2 and not workbench:
        return "watch-go"
    return "go"


def _native_route(revision, lanes, workbench):
    """Return the decoded native answer, or None when unusable."""
    if _native_call is None:
        return None
    try:
        code = _native_call("ccc_route", revision, lanes, int(workbench))
    except Exception:
        return None
    if type(code) is not int:
        return None
    return _ROUTE_CODES.get(code)


def next_command(revision, lanes, workbench):
    """Return routing advice for an approved run, not execution authority."""
    if (
        type(revision) is not int
        or type(lanes) is not int
        or type(workbench) is not bool
    ):
        return None
    if not (1 <= revision <= 255 and 1 <= lanes <= 8):
        return None
    expected = _python_route(revision, lanes, workbench)
    native = _native_route(revision, lanes, workbench)
    if native is not None and native == expected:
        return native
    return expected
