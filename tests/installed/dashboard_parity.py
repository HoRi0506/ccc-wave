"""Compare installed scripts/wave directories with optional read-only run history."""
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
import json
from pathlib import Path
import random
import sys
from unittest.mock import patch


SYMBOLS = dict(retry_labels="ccc_retry", request_history="ccc_history",
               connection_action="ccc_connection", delivery_match="ccc_delivery")


def module(root, name):
    spec = spec_from_file_location("parity_" + name, root / (name + ".py"))
    result = module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def retry_labels(check):
    for first, last, work in product(("pending", "verified", "revise"),
                                     ("pending", "revise", "verified"), (True, False)):
        rows = [(0, 0, "odyssey", 0, first), (0, 1, "odyssey", 1, last)]
        if work:
            rows.append((1, 2, "work", 1, "pending"))
        check("_reason", rows, 1)
    rand = random.Random(565)
    for _ in range(3500):
        rows = []
        for idx in range(rand.randrange(14)):
            stage = rand.choice(["odyssey", "work", "review"])
            lane = rand.randint(0 if stage == "odyssey" else 1, 3)
            status = rand.choice(["pending", "running", "verified", "revise", "anchor", "failed"])
            rows.append((rand.choice([0, 1, 2, 10**50]), idx, stage, lane, status))
        for lane in (1, 2, 3):
            check("_reason", rows, lane)


def request_history(check):
    def snapshot(session, mode, title):
        plan = dict(mode=mode)
        if mode == "code":
            plan["root"] = "/project"
        return dict(scope=dict(session=session, selection={"roots": ["src"]}),
                    titles=["wave", title, "job", "review"], plan=plan)
    for session, mode, mode2, title, rev, outcome, running in product(
            ("a", "b"), ("code", "research"), ("code", "research"), ("A", "B"),
            (1, 2, 254, 255, True, 10**30), ("anchor", "revise", "failed", "verified"),
            (False, True)):
        left = snapshot("a", mode, "A")
        right = snapshot(session, mode2, title)
        rows = [["result", 0, 0, outcome, "", ""]]
        if running:
            rows.append(["work", 1, 0, "running", "", ""])
        frame = dict(rows=rows, revision=rev, demo=False)
        check("eligible", left, right, frame)
        left["revision"] = rev
        check("eligible", left, right, frame)
        right["scope"]["selection"] = None
        check("eligible", left, right, frame)


def connection_action(check):
    states = ("connected", "offline", "disconnected", "unknown", "busy", "", None, [], {})
    for args in product(states, [0, 1, None, "session", True, False], [None, True, False, 0, 1]):
        check("action", *args)


def delivery_match(check):
    def frame(state, revision=2, seq=4, session="a"):
        rows = [] if state is None else [["result", 0, 0, state, "", ""]]
        return dict(id="c"*16, session=session*16, revision=revision, demo=False, seq=seq, rows=rows)
    for expects, result, revision, sequence, session, extra in product(
            ("verified", "anchor"), (None, "pending", "failed", "revise", "verified", "anchor"),
            (1, 2, 3, True, 256), (3, 4, 5, 10**50), ("a", "b"),
            ("none", "duplicate", "previous", "other", "bad")):
        expected = frame(expects)
        current = frame(result, revision, sequence, session)
        entries = [{"frame": current}]
        if extra != "none":
            entries.append({"duplicate": entries[0], "previous": {"frame": frame("failed", 1)},
                            "other": {"frame": dict(current, id="d"*16)}, "bad": {}}[extra])
        check("match", dict(entries=entries), expected)
    check("match", dict(entries=[]), frame("verified"))


def replay(check, name, history):
    previous = None
    for folder in [history] + sorted(history.glob("revision-*"), key=lambda p: int(p.name[9:])):
        snap = json.loads((folder / "plan.json").read_text())
        frame = json.loads((folder / "frame.json").read_text())
        if name == "retry_labels" and previous:
            for language in ("ko", "ja", "en", "fr"):
                localized = dict(snap, plan=dict(snap["plan"], locale=language))
                labels = snap["titles"][2:]
                check("decorate", folder, history, localized, labels)
                check("decorate", folder, history, dict(localized, previous_head="invalid"), labels)
        if name == "request_history" and previous:
            check("eligible", previous[0], snap, previous[1])
        if name == "delivery_match":
            check("match", {"entries": [{"frame": frame}]}, frame)
        previous = snap, frame


def decision_probe(root, name):
    """Override just the scalar answer and verify that the caller consumes it."""
    import native_metrics
    base = dict(id="a"*16, session="b"*16, revision=2, demo=False, seq=8)
    expected = dict(base, rows=[["result", 0, 0, "verified", "", ""]])
    stale = dict(base, seq=7, rows=[["result", 0, 0, "failed", "", ""]])
    snap = dict(scope=dict(session="a", selection=None), plan=dict(mode="code", root="/p"),
                titles=["A", "B", "", ""])
    frame = dict(revision=1, demo=False, rows=[["result", 0, 0, "anchor", "", ""]])
    cases = {
        "delivery_match": ("match", (dict(entries=[dict(frame=stale)]), expected),
                           (1, 2, 1), 0, "missing"),
        "retry_labels": ("_reason", ([(8, 2, "review", 1, "verified")], 1),
                         (2, 2, 0, 1), 1, "work"),
        "request_history": ("eligible", (snap, snap, frame), (1, 1, 1, 1, 1), 0, False),
        "connection_action": ("action", ("offline", True, False), (2, 1, 0), 3, "needs_attention"),
    }
    method, args, flags, answer, wanted = cases[name]
    with patch.object(native_metrics, "call", return_value=answer) as probe:
        actual = getattr(module(root, name), method)(*args)
        probe.assert_called_once_with(SYMBOLS[name], *flags)
        assert actual == wanted, (name, actual)
    print("PASS delegation", name)


def compare(root, original, name, history, fallback):
    import native_metrics
    calls = Counter()
    errors = []
    original_call = native_metrics.call

    def observe(symbol, *args):
        calls[symbol] += 1
        if fallback:
            return None
        result = original_call(symbol, *args)
        if result in (-1, None):
            errors.append((symbol, args, result))
        return result

    count = 0
    with patch.object(native_metrics, "call", observe):
        old = module(original, name)
        new = module(root, name)

        def check(method, *args):
            nonlocal count
            wanted = getattr(old, method)(*args)
            actual = getattr(new, method)(*args)
            if type(wanted) is not type(actual) or wanted != actual:
                raise AssertionError((method, count, wanted, actual))
            count += 1

        globals()[name](check)
        if history:
            replay(check, name, history)
    assert not errors, errors[:1]
    assert calls[SYMBOLS[name]], name
    print("PASS", name, "fallback" if fallback else "native", count, dict(calls))


if __name__ == "__main__":
    new_dir, old_dir = map(lambda s: Path(s).resolve(), sys.argv[1:3])
    sys.path[:0] = [str(new_dir), str(new_dir.parent)]
    run = Path(sys.argv[4]).resolve() if len(sys.argv) > 4 else None
    decision_probe(new_dir, sys.argv[3])
    for mode in (False, True):
        compare(new_dir, old_dir, sys.argv[3], run, mode)
