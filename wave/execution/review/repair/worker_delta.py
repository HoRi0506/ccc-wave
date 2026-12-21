"""Exact-replacement answers for first-turn workers.

The worker may answer an eligible file with one replacement instead of its
whole content. Callers only ever see restored, complete files.
"""

import hashlib
import json
import logging

_PROMPT_LIMIT = 327680
_SOURCE_MIN = 4096
_SOURCE_MAX = 81920
_FIELD = "delta_base_sha256"
_KEYS = {"base_sha256", "old", "new"}
_FORMAT_ERROR = {"format_error": "answer_json"}
_FULL = 'Return {"files":{"relative path":"entire updated UTF-8 content"}}.'
_DELTA = (
    'Return {"files":{"relative path":VALUE}}, where VALUE is either the '
    'entire updated UTF-8 content as a string or, only for a path listed in '
    'input.' + _FIELD + ', one exact replacement '
    '{"base_sha256":"digest listed for that path","old":"exact source text",'
    '"new":"replacement text"} with exactly those three string keys; old must '
    'be nonempty and occur exactly once in the source, counting overlaps, so '
    'include enough context, and use full content when one replacement is '
    'not enough.')
_LOG = logging.getLogger(__name__)


class _InvalidDelta(Exception):
    """An in-scope answer value that cannot be restored."""


def _allowed(peers, stage, role, data):
    """Check everything except the turn and the prompt."""
    if (peers is None or stage != "work" or not isinstance(role, dict)
            or role.get("provider") not in ("codex", "claude")
            or role.get("role", "work") != "work"
            or getattr(peers, "repair_answers", False) is not True
            or not getattr(peers, "assignment", None)
            or not isinstance(data, dict)
            or any(key in data for key in
                   ("previous", "findings", "format_error"))):
        return False
    task = data.get("task")
    if (not isinstance(task, dict) or "tests" in task
            or not isinstance(data.get("sources"), dict)):
        return False
    files = task.get("files")
    return (isinstance(files, list) and bool(files)
            and all(isinstance(path, str) and path for path in files))


def _bases(files, sources):
    """Map each delta-capable path to its (text, sha256)."""
    bases = {}
    for path in files:
        text = sources.get(path)
        if not isinstance(text, str):
            continue
        try:
            raw = text.encode("utf-8")
        except UnicodeError:
            continue  # Not representable as a UTF-8 file: full content only.
        if _SOURCE_MIN <= len(raw) <= _SOURCE_MAX:
            bases[path] = (text, hashlib.sha256(raw).hexdigest())
    return bases


def _prepare(data, prompt, bases):
    """Return the delta prompt, or None when the original must be used."""
    if (not bases or not isinstance(prompt, bytes)
            or len(prompt) > _PROMPT_LIMIT):
        return None
    try:
        document = json.loads(prompt)
    except (ValueError, RecursionError):
        return None
    if not isinstance(document, dict) or set(document) != {"contract", "input"}:
        return None
    contract, shown = document["contract"], document["input"]
    if (not isinstance(contract, str) or not contract.startswith(_FULL)
            or not isinstance(shown, dict) or _FIELD in shown):
        return None
    # Digests must describe exactly what the worker is shown.
    task, sources = shown.get("task"), shown.get("sources")
    if (not isinstance(task, dict) or not isinstance(sources, dict)
            or task.get("files") != data["task"]["files"]
            or any(sources.get(path) != text
                   for path, (text, _) in bases.items())):
        return None
    document["contract"] = _DELTA + contract[len(_FULL):]
    shown[_FIELD] = {path: digest for path, (_, digest) in bases.items()}
    try:
        encoded = json.dumps(document, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")
    except (ValueError, RecursionError):
        return None
    return encoded if len(encoded) <= _PROMPT_LIMIT else None


def _apply(edit, base):
    """Restore one complete file from an exact replacement."""
    if base is None:
        raise _InvalidDelta("replacement not offered for this path")
    if (not isinstance(edit, dict) or set(edit) != _KEYS
            or not all(isinstance(value, str) for value in edit.values())):
        raise _InvalidDelta("malformed replacement")
    text, digest = base
    old, new = edit["old"], edit["new"]
    if edit["base_sha256"] != digest:
        raise _InvalidDelta("base digest mismatch")
    start = text.find(old) if old else -1
    if start < 0 or text.find(old, start + 1) >= 0:
        raise _InvalidDelta("old text must occur exactly once")
    result = text[:start] + new + text[start + len(old):]
    if result == text:
        raise _InvalidDelta("unchanged content")
    if "\0" in result or not result.strip():
        raise _InvalidDelta("NUL or blank content")
    try:
        size = len(result.encode("utf-8"))
    except UnicodeError as error:
        raise _InvalidDelta("content is not UTF-8") from error
    if size > _SOURCE_MAX:
        raise _InvalidDelta("content too large")
    return result


def _restore(reply, files, bases):
    """Return a full-file reply; raise ValueError when out of scope."""
    if reply == _FORMAT_ERROR:
        return reply
    if (not isinstance(reply, dict) or set(reply) != {"files"}
            or not isinstance(reply["files"], dict)):
        raise ValueError("worker answer must contain only files")
    # Check every path first so a bad delta cannot mask a scope violation.
    if any(path not in files for path in reply["files"]):
        raise ValueError("worker answer contains a path outside task.files")
    restored = {}
    for path, value in reply["files"].items():
        if isinstance(value, str):
            restored[path] = value
            continue
        try:
            restored[path] = _apply(value, bases.get(path))
        except _InvalidDelta as error:
            _LOG.info("worker delta rejected for %s: %s", path, error)
            return dict(_FORMAT_ERROR)
    return {"files": restored}


def dispatch(peers, stage, lane, role, data, call, normal):
    """Call normal exactly once, offering replacements when eligible."""
    if not _allowed(peers, stage, role, data):
        return normal(*call)
    files = tuple(data["task"]["files"])
    bases = _bases(files, data["sources"])
    bundle, call_role, prompt, stopped = call
    prepared = _prepare(data, prompt, bases)
    if prepared is None or peers.turn(stage, lane) != 0:
        return normal(*call)
    session, reply = normal(bundle, call_role, prepared, stopped)
    return session, _restore(reply, files, bases)
