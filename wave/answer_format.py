"""Context-local handling for validated worker answer text."""

import contextlib
import contextvars
import json

__all__ = ["worker_answers", "decode_answer", "ANSWER_FORMAT_ERROR"]

ANSWER_FORMAT_ERROR = "answer_json"

_ENABLED = contextvars.ContextVar("answer_format_worker_answers", default=False)


@contextlib.contextmanager
def worker_answers(enabled):
    """Enable answer format handling in this context only for literal True."""
    token = _ENABLED.set(enabled is True)
    try:
        yield
    finally:
        _ENABLED.reset(token)


def decode_answer(decode, text):
    """Call decode(text) once and return its result unchanged.

    Only when enabled in the current context and text is exactly a str,
    a json.JSONDecodeError is converted into a fixed format error mapping
    that carries no raw data. All other exceptions propagate.
    """
    if not (_ENABLED.get() is True and type(text) is str):
        return decode(text)
    try:
        return decode(text)
    except json.JSONDecodeError:
        return {"format_error": ANSWER_FORMAT_ERROR}
