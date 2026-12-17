"""Private single-use repair sessions."""

import copy
import hashlib
import json
import os
import tempfile
import threading
import time

_LIMIT = 131072
_TTL = 900


def _fingerprint(role, data, pins):
    stable = {key: value for key, value in data.items()
              if key not in ("previous", "findings")}
    encoded = json.dumps([role, stable, pins], sort_keys=True,
                         separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _cleanup(directory, timer=None):
    try:
        if timer is not None:
            timer.cancel()
    except Exception:
        pass
    try:
        directory.cleanup()
    except Exception:
        pass


def _expire(peers, lane, state):
    with peers.lock:
        states = peers._ccc_repair_sessions
        expired = states.get(lane) is state
        if expired:
            states.pop(lane)
    if expired:
        _cleanup(state["directory"])


def dispatch(peers, stage, lane, role, data, prompt, stopped, normal):
    bundle = dict(images=peers.pins if peers is not None else {})
    if (peers is None or os.environ.get("CCC_CLAUDE_REPAIR_FORK") != "1"
            or stage != "work" or not isinstance(role, dict)
            or role.get("provider") != "claude"
            or getattr(peers, "repair_answers", False) is not True
            or not getattr(peers, "assignment", None)
            or not isinstance(data, dict)
            or not isinstance(data.get("task"), dict)
            or not isinstance(data.get("sources"), dict)
            or "tests" in data["task"]):
        return normal(bundle, role, prompt, stopped)

    try:
        encoded = prompt.encode("utf-8") if isinstance(prompt, str) else prompt
        fits = isinstance(encoded, bytes) and len(encoded) <= _LIMIT
        fingerprint = _fingerprint(role, data, bundle["images"])
    except (TypeError, ValueError, UnicodeError):
        fits, fingerprint = False, None

    turn = peers.turn(stage, lane)
    pending = None
    state = stale = None
    with peers.lock:
        states = getattr(peers, "_ccc_repair_sessions", None)
        if states is None:
            states = {}
            peers._ccc_repair_sessions = states
        if turn == 0:
            candidate = states.pop(lane, None)
            if isinstance(candidate, dict):
                stale = candidate
            if fits:
                pending = object()
                states[lane] = pending
        elif turn == 1:
            candidate = states.pop(lane, None)
            if isinstance(candidate, dict):
                state = candidate
    if stale is not None:
        _cleanup(stale["directory"], stale.get("timer"))

    if state is not None:
        try:
            if (fits and fingerprint == state["fingerprint"]
                    and time.monotonic() - state["created"] < _TTL
                    and "previous" in data
                    and data["previous"] == state["reply"]
                    and isinstance(data.get("findings"), list)
                    and data["findings"]):
                from repair_transport import invoke
                return invoke(bundle, role, prompt, stopped,
                              cwd=state["directory"].name,
                              parent=state["session"])
        finally:
            _cleanup(state["directory"], state.get("timer"))
        return normal(bundle, role, prompt, stopped)

    if pending is None:
        return normal(bundle, role, prompt, stopped)

    directory = None
    try:
        directory = tempfile.TemporaryDirectory()
        from repair_transport import invoke
        session, reply = invoke(bundle, role, prompt, stopped,
                                cwd=directory.name)
    except BaseException:
        with peers.lock:
            if states.get(lane) is pending:
                states.pop(lane)
        if directory is not None:
            _cleanup(directory)
        raise

    published = None
    try:
        created = time.monotonic()
        published = dict(directory=directory, session=session,
                         reply=copy.deepcopy(reply), fingerprint=fingerprint,
                         created=created)
        timer = threading.Timer(_TTL, _expire, args=(peers, lane, published))
        timer.daemon = True
        published["timer"] = timer
        with peers.lock:
            retained = states.get(lane) is pending
            if retained:
                states[lane] = published
        if retained:
            timer.start()
        else:
            _cleanup(directory, timer)
    except BaseException:
        with peers.lock:
            current = states.get(lane)
            if current is pending or current is published:
                states.pop(lane)
        _cleanup(directory, published.get("timer") if published else None)
    return session, reply
