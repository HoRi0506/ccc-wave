"""Installed checks: native fork counters versus Python replay (Python 3.9).

Only the current installed scripts are checked here; pinned prior libraries
keep their own behaviour and are verified elsewhere.
"""

from unittest import mock

_PREFIX = "installed fork numbers: "
_GOOD = (b'{"type":"turn.completed","usage":{"input_tokens":10,'
         b'"cached_input_tokens":2,"output_tokens":1}}')
_COUNTS = (10, 2, 1)
_META = (b'{"type":"item.completed","item":{"type":"reasoning","id":"rs_1",'
         b'"meta":{"delta":-1,"ratio":1.25,"rate":1e-2,"deep":[-1,[1.25,{"x":1e-2}]]}}}')


def _require(condition, message):
    if not condition:
        raise RuntimeError(_PREFIX + message)


def _turn(input_tokens, cached, output, tail=b""):
    return (b'{"type":"turn.completed","usage":{"input_tokens":' + input_tokens
            + b',"cached_input_tokens":' + cached + b',"output_tokens":' + output
            + b'}' + tail + b'}')


def _native_cases():
    nested = (b',"metadata":{"delta":-1,"ratio":1.25,"rate":1e-2,'
              b'"items":[{"x":-1},[1.25,1e-2]]}')
    return (
        ("nested metadata in completed event", _turn(b"10", b"2", b"1", nested)),
        ("metadata event before completion", _META + b"\n" + _GOOD),
        ("metadata event after completion", _GOOD + b"\n" + _META + b"\n"),
    )


def _retry_cases():
    return (
        ("input 1.0", _turn(b"1.0", b"0", b"1"), None),
        ("cached 1.0", _turn(b"10", b"1.0", b"1"), None),
        ("output 1.0", _turn(b"10", b"2", b"1.0"), None),
        ("input -0", _turn(b"-0", b"0", b"1"), (0, 0, 1)),
        ("cached -0", _turn(b"10", b"-0", b"1"), (10, 0, 1)),
        ("output -0", _turn(b"10", b"2", b"-0"), (10, 2, 0)),
        ("truncated JSON", _GOOD[:-2], None),
        ("trailing invalid line", _GOOD + b"\n{", None),
        ("invalid metadata line", b'{"meta":-}\n' + _GOOD, None),
    )


def _is_counts(value):
    return (type(value) is tuple and len(value) == 3
            and all(type(item) is int for item in value))


def _check(fork_usage, label, raw, expected, retries):
    baseline = fork_usage._python_counts(raw)
    _require(baseline == expected and (expected is None or _is_counts(baseline)),
             "{}: Python baseline expected {!r}, got {!r}".format(label, expected, baseline))
    original = fork_usage._python_counts
    with mock.patch.object(fork_usage, "_python_counts", wraps=original) as python:
        actual = fork_usage._counts(raw)
    _require(fork_usage._python_counts is original, label + ": _python_counts was not restored")
    _require(actual == baseline and (actual is None or _is_counts(actual)),
             "{}: expected {!r}, got {!r}".format(label, baseline, actual))
    _require(python.call_count == retries,
             "{}: expected {} Python replay call(s), got {}".format(label, retries, python.call_count))
    if retries:
        _require(python.call_args == mock.call(raw), label + ": Python replay received other bytes")


def _check_fallback(native_metrics, fork_usage, loaded):
    stored = native_metrics._functions
    _require(stored is loaded, "cached _functions is not the loaded dictionary")
    reduced = {name: function for name, function in loaded.items() if name != "ccc_fork_json"}
    _require("ccc_fork_json" not in reduced and len(reduced) == len(loaded) - 1,
             "reduced function copy is wrong")
    with mock.patch.object(native_metrics, "_functions", reduced):
        _require(native_metrics._load() is reduced, "patched _functions was not used by _load")
        _check(fork_usage, "fallback without ccc_fork_json", _GOOD, _COUNTS, 1)
    _require(native_metrics._functions is stored, "_functions was not restored after fallback")
    _require(native_metrics._load() is loaded, "_load no longer returns the cached dictionary")
    _require("ccc_fork_json" in loaded, "loaded dictionary lost ccc_fork_json")


def verify(native_metrics):
    import fork_usage

    loaded = native_metrics._load()
    _require(isinstance(loaded, dict), "native metrics did not load a dictionary")
    native = loaded.get("ccc_fork_json")
    _require(callable(native), "current installed library lacks callable ccc_fork_json")
    _require(fork_usage.native_metrics is native_metrics,
             "fork_usage.native_metrics is not the installed native_metrics module")
    _require(fork_usage.fork_json is not None, "fork_usage could not import fork_json")
    _require(native_metrics._functions is loaded, "_load did not return the cached dictionary")
    snapshot = dict(loaded)
    for label, raw in _native_cases():
        _check(fork_usage, label, raw, _COUNTS, 0)
    for label, raw, expected in _retry_cases():
        _check(fork_usage, label, raw, expected, 1)
    _check_fallback(native_metrics, fork_usage, loaded)
    _require(native_metrics._functions is loaded, "_functions changed during checks")
    _require(loaded.keys() == snapshot.keys()
             and all(loaded[name] is function for name, function in snapshot.items()),
             "loaded native functions changed during checks")
    _require(loaded.get("ccc_fork_json") is native, "ccc_fork_json identity changed")
    label, raw = _native_cases()[0]
    _check(fork_usage, label + " after restore", raw, _COUNTS, 0)
    print("PASS: installed fork numbers")
