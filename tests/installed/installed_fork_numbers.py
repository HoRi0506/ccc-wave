"""Installed checks: native fork counters versus Python replay (Python 3.9).

Only the current installed scripts are checked here; pinned prior libraries
keep their own behaviour and are verified elsewhere.
Explicit exceptions keep all checks active under -B and -OB.
"""

from unittest import mock

_PREFIX = "installed fork numbers: "
_USAGE = b'{"input_tokens":10,"cached_input_tokens":2,"output_tokens":1}'
_GOOD = b'{"type":"turn.completed","usage":' + _USAGE + b'}'
_COUNTS = (10, 2, 1)
_META = (b'{"type":"item.completed","item":{"type":"reasoning","id":"rs_1",'
         b'"meta":{"delta":-1,"ratio":1.25,"rate":1e-2,"deep":[-1,[1.25,{"x":1e-2}]]}}}')
_TYPE_ALIAS = b'"turn\\u002ecompleted"'
# Name, value in _GOOD, and a replacement that is wrong as the final value.
_FIELDS = (
    (b"type", b'"turn.completed"', b'"other"'),
    (b"usage", _USAGE, b'{}'),
    (b"input_tokens", b"10", b"1"),
    (b"cached_input_tokens", b"2", b"11"),
    (b"output_tokens", b"1", b"-1"),
)


def _require(condition, message):
    if not condition:
        raise RuntimeError(_PREFIX + message)


def _turn(input_tokens, cached, output, tail=b""):
    return (b'{"type":"turn.completed","usage":{"input_tokens":' + input_tokens
            + b',"cached_input_tokens":' + cached + b',"output_tokens":' + output
            + b'}' + tail + b'}')


def _native_cases():
    nested = b',"metadata":{"delta":-1,"ratio":1.25,"rate":1e-2,"items":[{"x":-1},[1.25,1e-2]]}'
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


def _repeat(name, good, *values):
    key = b'"' + name + b'":'
    return _GOOD.replace(key + good, b",".join(key + value for value in values), 1)


def _duplicate_native_cases():
    for name, good, _ in _FIELDS[2:]:
        for olds in ((b"0",), (good,), (b"11",), (b"11", b"0")):
            yield "duplicate {!r} after {!r}".format(name, olds), _repeat(name, good, *olds, good)
        nested = b',"meta":[{"' + name + b'":0,"' + name + b'":1}]'
        yield "nested duplicate {!r}".format(name), _turn(b"10", b"2", b"1", nested)
    yield "all counters duplicated", _GOOD.replace(
        b'"usage":{', b'"usage":{"output_tokens":0,"cached_input_tokens":11,"input_tokens":1,', 1)
    name, good, bad = _FIELDS[0]
    for last in (good, _TYPE_ALIAS):
        for first in (bad, b"null", good, _TYPE_ALIAS):
            yield "type {!r} then {!r}".format(first, last), _repeat(name, good, first, last)
    nested = b',"meta":[{"type":' + bad + b',"type":' + _TYPE_ALIAS + b'}]'
    yield "nested duplicate type", _turn(b"10", b"2", b"1", nested)
    for event in (b'{"type":0,"type":0}\n', b'{"type":' + good + b',"type":' + bad + b'}\n'):
        yield "duplicate type in unrelated event {!r}".format(event), event + _GOOD


def _duplicate_retry_cases():
    yield "duplicate usage in unrelated event", b'{"usage":0,"usage":0}\n' + _GOOD, _COUNTS
    name, good, bad = _FIELDS[0]
    for first, last in ((good, bad), (_TYPE_ALIAS, bad), (good, b"null"), (_TYPE_ALIAS, b"null")):
        yield "type {!r} then {!r}".format(first, last), _repeat(name, good, first, last), None
    for name, good, bad in _FIELDS[2:]:
        for invalid in (b"-1", b"1.0", b"null"):
            yield ("duplicate {!r} first {!r}".format(name, invalid),
                   _repeat(name, good, invalid, good), _COUNTS)
        # The input and cached replacements leave a final cached > input.
        for invalid in sorted({b"-1", b"1.0", bad}):
            yield ("duplicate {!r} final {!r}".format(name, invalid),
                   _repeat(name, good, good, invalid), None)


def _aliases(word):
    lower = [b"\\u%04x" % code for code in word]
    variants = [b"".join(lower), b"".join(b"\\u%04X" % code for code in word)]
    return tuple(variants + [word[:i] + code + word[i + 1:] for i, code in enumerate(lower)])


def _large_cases():
    tail = (b',"meta\\u0064ata":{"text":"' + b"x" * 32768
            + "한글😀".encode("utf-8")
            + b'\\ud83d\\ude00\\ud800\\\\end","a\\u0062":1}')
    raw = _turn(b"10", b"2", b"1", tail)
    mixed = raw.replace(b'"turn.completed"', b'"other","type":' + _TYPE_ALIAS, 1)
    _require(mixed.count(_TYPE_ALIAS) == 1, "large duplicate type fixture lacks its alias")
    aliased = _GOOD.replace(b"{", b"{" + b" " * 32768, 1)
    for name, _, _ in _FIELDS:
        _require(aliased.count(b'"' + name + b'":') == 1, "large alias fixture lacks a plain key")
        aliased = aliased.replace(b'"' + name + b'":', b'"' + _aliases(name)[0] + b'":', 1)
    for line in (raw, mixed, aliased):
        _require(len(line) >= 32768 and b"\n" not in line, "large fixture is short or multiline")
    return (("large unrelated escaped metadata", raw),
            ("large duplicate type with escaped completion", mixed),
            ("large padded event with every reserved key escaped", aliased))


def _escape_native_cases():
    unrelated = (
        r"tag\u0021", r"typ\u0065s", r"\u0074yp", r"output\u005Ftokens_",
        r"ty\\u0070e", r"turn\\u002ecompleted", r"type\\", r"ty\/pe",
        r'ty\"pe', r"type\n", r"input\btokens", r"typ\u00e9",
        "한글", "😀", r"\ud55c\uae00", r"\uD83D\uDE00", r"t\ud800ype",
        r"turn\u2024completed", r"turn\ud800.completed",
    )
    for index, text in enumerate(unrelated):
        escaped = text.encode("utf-8")
        label = "unrelated escaped string {}".format(index)
        yield label + " root key", _turn(b"10", b"2", b"1", b',"' + escaped + b'":0')
        yield label + " usage key", _GOOD.replace(
            b'"usage":{', b'"usage":{"' + escaped + b'":0,', 1)
        nested = b',"meta":{"' + escaped + b'":[{"value":"' + escaped + b'"}]}'
        yield label + " nested metadata", _turn(b"10", b"2", b"1", nested)
        event = b'{"type":"' + escaped + b'"}'
        yield label + " type before", event + b"\n" + _GOOD
        yield label + " type after", _GOOD + b"\n" + event + b"\n"
    for index, alias in enumerate(_aliases(b"turn.completed")):
        yield "completed value alias {}".format(index), _GOOD.replace(b"turn.completed", alias, 1)
        nested = b',"meta":{"type":"' + alias + b'"}'
        yield "nested completed value alias {}".format(index), _turn(b"10", b"2", b"1", nested)
    yield "unrelated escaped value", _turn(
        b"10", b"2", b"1", b',"ta\\u0067":"turn\\u002ecompleted"')
    yield from _large_cases()


def _escape_cases():
    for name, good, bad in _FIELDS:
        aliases = _aliases(name)
        token = b'"' + name + b'":' + good
        for index, alias in enumerate(aliases):
            event = b'{"' + alias + b'":0}'
            raws = (_GOOD.replace(token, b'"' + alias + b'":' + good, 1),
                    _turn(b"10", b"2", b"1", b',"meta":' + event), event + b"\n" + _GOOD)
            for place, raw in zip(("alone", "nested", "in unrelated event"), raws):
                yield "reserved {!r} alias {} {}".format(name, index, place), raw, _COUNTS, 0
        # Duplicate usage and any negative counter always request Python replay.
        replay = int(name in (b"usage", b"output_tokens"))
        orders = ((name, name), (name, aliases[0]), (aliases[0], name), (aliases[0], aliases[2]))
        for order, (first, second) in enumerate(orders):
            for left, right, expected, retries in ((bad, good, _COUNTS, replay), (good, bad, None, 1)):
                replacement = b'"' + first + b'":' + left + b',"' + second + b'":' + right
                label = "duplicate alias {!r} order {} final {!r}".format(name, order, right)
                yield label, _GOOD.replace(token, replacement, 1), expected, retries
    for escaped in (b"ty\\u007", b"ty\\u00zze", b"ty\\qe", b"ty\\U0079", b"ty\\x41"):
        yield ("malformed escaped key {!r}".format(escaped),
               _turn(b"10", b"2", b"1", b',"' + escaped + b'":0'), None, 1)
        yield ("malformed escaped type {!r}".format(escaped),
               b'{"type":"' + escaped + b'"}\n' + _GOOD, None, 1)
    for invalid in (b"\xff", b"\xc3", b"\xc0\xaf", b"\xed\xa0\x80", b"\xf4\x90\x80\x80"):
        event = b'{"ta\\u0067":"' + invalid + b'"}'
        yield "invalid UTF8 before {!r}".format(invalid), event + b"\n" + _GOOD, None, 1
        event = b'{"a\\u0062' + invalid + b'":0}'
        yield "invalid UTF8 after {!r}".format(invalid), _GOOD + b"\n" + event, None, 1
    yield "truncated escaped trailing event", _GOOD + b'\n{"a\\u0062"', None, 1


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
    _require(python.call_args_list == [mock.call(raw)] * retries,
             "{}: expected {} Python replay call(s) with the input bytes, got {} call(s)".format(
                 label, retries, python.call_count))


def _check_fallback(native_metrics, fork_usage, loaded):
    stored = native_metrics._functions
    _require(stored is loaded, "cached _functions is not the loaded dictionary")
    reduced = {name: function for name, function in loaded.items() if name != "ccc_fork_json"}
    _require("ccc_fork_json" not in reduced and len(reduced) == len(loaded) - 1,
             "reduced function copy is wrong")
    with mock.patch.object(native_metrics, "_functions", reduced):
        _require(native_metrics._load() is reduced, "patched _functions was not used by _load")
        for label, raw in (("fallback", _GOOD),) + _large_cases():
            _check(fork_usage, label + " without ccc_fork_json", raw, _COUNTS, 1)
        _require(native_metrics._functions is reduced and native_metrics._load() is reduced,
                 "fallback checks changed the reduced cached dictionary")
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
    for cases in (_native_cases, _escape_native_cases, _duplicate_native_cases):
        for label, raw in cases():
            _check(fork_usage, label, raw, _COUNTS, 0)
    for cases in (_retry_cases, _duplicate_retry_cases):
        for label, raw, expected in cases():
            _check(fork_usage, label, raw, expected, 1)
    for label, raw, expected, retries in _escape_cases():
        _check(fork_usage, label, raw, expected, retries)
    _check_fallback(native_metrics, fork_usage, loaded)
    _require(native_metrics._functions is loaded, "_functions changed during checks")
    _require(loaded.keys() == snapshot.keys()
             and all(loaded[name] is function for name, function in snapshot.items()),
             "loaded native functions changed during checks")
    _require(loaded.get("ccc_fork_json") is native, "ccc_fork_json identity changed")
    for label, raw in _native_cases()[:1] + _large_cases():
        _check(fork_usage, label + " after restore", raw, _COUNTS, 0)
    for name in ("numbers", "escapes", "duplicates"):
        print("PASS: installed fork " + name)
