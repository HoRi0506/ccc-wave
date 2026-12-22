"""Private single-use repair sessions."""

import hashlib
import importlib
import json
import os
import re
import tempfile
import threading
import time
import weakref
from contextlib import suppress

_LIMIT = 131072
_TTL = 900
_FLAGS = {"claude": "CCC_CLAUDE_REPAIR_FORK", "codex": "CCC_CODEX_REPAIR_FORK"}
_REVIEW_FLAGS = {"claude": "CCC_CLAUDE_REVIEW_FORK",
                 "codex": "CCC_CODEX_REVIEW_FORK"}
_MODULES = {"claude": "repair_transport", "codex": "codex_fork"}
_NAME = "_ccc_repair_sessions"
_KEY = re.compile(r"[0-9a-fA-F]{64}")
_MIN_FLAG = "CCC_CODEX_REPAIR_MIN_BYTES"
_DECIMAL = re.compile(r"0|[1-9][0-9]{0,5}")


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _fingerprint(role, data, pins):
    stable = {key: value for key, value in data.items()
              if key not in ("previous", "findings")}
    return hashlib.sha256(_canonical([role, stable, pins])).hexdigest()


def _digest(value):
    try:
        return hashlib.sha256(_canonical(value)).hexdigest()
    except (TypeError, ValueError, UnicodeError, RecursionError):
        return None


def _minimum(provider):
    """Return the Codex minimum prompt size, 0 if unset, None if invalid."""
    raw = os.environ.get(_MIN_FLAG, "0") if provider == "codex" else "0"
    if not _DECIMAL.fullmatch(raw):
        return None
    value = int(raw)
    return value if value <= _LIMIT else None


def _valid_findings(findings):
    return (isinstance(findings, list) and bool(findings)
            and all(isinstance(item, str) and item.strip()
                    for item in findings))


def _cancel(timer):
    with suppress(Exception):
        if timer is not None:
            timer.cancel()


def _cleanup(directory, timer=None):
    _cancel(timer)
    with suppress(Exception):
        directory.cleanup()


def _reference(peers):
    try:
        return weakref.ref(peers)
    except TypeError:
        return lambda: peers


def _expire(reference, lane, state, states=None):
    peers = reference()
    if peers is None:
        _cleanup(state["directory"])
        return
    with peers.lock:
        if states is None:
            states = getattr(peers, _NAME, None)
        won = isinstance(states, dict) and states.get(lane) is state
        if won:
            states.pop(lane)
    if won:
        _cleanup(state["directory"])


def _states(peers, name=_NAME):
    states = getattr(peers, name, None)
    if not isinstance(states, dict):
        states = {}
        setattr(peers, name, states)
    return states


def _invoker(provider):
    return importlib.import_module(_MODULES[provider]).invoke


def _delta():
    return importlib.import_module("repair_delta")


def _selected(peers, stage, role, data):
    provider = role.get("provider") if isinstance(role, dict) else None
    if (peers is None or stage != "work" or not isinstance(provider, str)
            or provider not in _FLAGS
            or os.environ.get(_FLAGS[provider]) != "1"
            or role.get("role", "work") != "work"
            or getattr(peers, "repair_answers", False) is not True
            or not getattr(peers, "assignment", None)
            or not isinstance(data, dict)
            or not isinstance(data.get("task"), dict)
            or not isinstance(data.get("sources"), dict)
            or "tests" in data["task"]):
        return None
    return provider


def _publish(peers, lane, states, pending, state):
    timer = None
    try:
        if state["reply"] is not None:
            timer = threading.Timer(_TTL, _expire, args=(
                _reference(peers), lane, state, states))
            timer.daemon = True
            state["timer"] = timer
        with peers.lock:
            retained = timer is not None and states.get(lane) is pending
            if retained:
                states[lane] = state
            elif states.get(lane) is pending:
                states.pop(lane)
        if retained:
            timer.start()
            return
    except BaseException:
        with peers.lock:
            current = states.get(lane)
            if current is pending or current is state:
                states.pop(lane)
    _cleanup(state["directory"], timer)


def _first(peers, lane, call, normal, encoded, key, fingerprint, invoker,
           digest=_digest, name=_NAME):
    valid = isinstance(key, str) and _KEY.fullmatch(key)
    pending = object() if valid else None
    with peers.lock:
        states = _states(peers, name)
        candidate = states.pop(lane, None)
        if pending is not None:
            states[lane] = pending
    if isinstance(candidate, dict):
        _cleanup(candidate.get("directory"), candidate.get("timer"))
    if pending is None:
        return normal(*call)

    directory = None
    try:
        directory = tempfile.TemporaryDirectory()
        bundle, role, _, stopped = call
        result = invoker()(bundle, role, encoded, stopped, cwd=directory.name)
        session, reply = result
    except BaseException:
        with peers.lock:
            if states.get(lane) is pending:
                states.pop(lane)
        if directory is not None:
            _cleanup(directory)
        raise

    _publish(peers, lane, states, pending,
             dict(directory=directory, session=session, reply=digest(reply),
                  fingerprint=fingerprint, key=key,
                  created=time.monotonic()))
    return result


def _eligible(state, data, fits, fingerprint):
    return (fits and fingerprint is not None
            and fingerprint == state["fingerprint"]
            and time.monotonic() - state["created"] < _TTL
            and state["reply"] is not None
            and "previous" in data
            and _digest(data["previous"]) == state["reply"]
            and _valid_findings(data.get("findings")))


def _repair(peers, lane, call, normal, encoded, reduce, invoker, name=_NAME):
    with peers.lock:
        state = _states(peers, name).pop(lane, None)
    if not isinstance(state, dict):
        return normal(*call)
    _cancel(state.get("timer"))
    try:
        reduced = reduce(state)
        if isinstance(reduced, bytes) and 0 < len(reduced) < len(encoded):
            bundle, role, _, stopped = call
            return invoker()(bundle, role, reduced, stopped,
                             cwd=state["directory"].name,
                             parent=state["session"])
    finally:
        _cleanup(state.get("directory"))
    return normal(*call)


def dispatch(peers, stage, lane, role, data, prompt, stopped, normal):
    bundle = dict(images=peers.pins if peers is not None else {})
    call = (bundle, role, prompt, stopped)
    provider = _selected(peers, stage, role, data)
    if provider is None:
        review = stage == "review" and (
            bool(getattr(peers, "_ccc_review_sessions", None))
            or isinstance(role, dict) and any(
                role.get("provider") == name and os.environ.get(flag) == "1"
                for name, flag in _REVIEW_FLAGS.items()))
        module = "review_session" if review else "worker_delta"
        return importlib.import_module(module).dispatch(
            peers, stage, lane, role, data, call, normal)

    try:
        encoded = prompt.encode("utf-8") if isinstance(prompt, str) else prompt
        fits = isinstance(encoded, bytes) and len(encoded) <= _LIMIT
        fingerprint = _fingerprint(role, data, bundle["images"])
    except (TypeError, ValueError, UnicodeError, RecursionError):
        encoded, fits, fingerprint = None, False, None
    minimum = _minimum(provider)
    fits = fits and minimum is not None and len(encoded) >= minimum

    def reduce(state):
        if _eligible(state, data, fits, fingerprint):
            return _delta().reduce(encoded, state["key"], data["findings"])
        return None

    turn = peers.turn(stage, lane)
    if turn == 0:
        key = _delta().initial(encoded) if fits else None
        return _first(peers, lane, call, normal, encoded, key, fingerprint,
                      lambda: _invoker(provider))
    if turn == 1:
        return _repair(peers, lane, call, normal, encoded, reduce,
                       lambda: _invoker(provider))
    return normal(*call)
