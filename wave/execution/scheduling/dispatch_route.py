"""CCC orchestrator decision support."""

from native_decision import exact_int

try:
    from native_metrics import call as _native_call
except Exception:
    _native_call = None

_ROUTE_CODES = {1: "go", 2: "watch-go"}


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
    code = exact_int(_native_call, "ccc_route", revision, lanes, int(workbench))
    native = _ROUTE_CODES.get(code)
    watch = revision == 1 and lanes >= 2 and not workbench
    expected = "watch-go" if watch else "go"
    return native if native == expected else expected
