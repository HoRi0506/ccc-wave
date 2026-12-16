"""Setup session presence.

Optional, best-effort registration of the current agent session with a local
status board listening on a Unix datagram socket. Only a keyed, irreversible
alias of the session id is sent; the raw id and endpoint never leave.

Sending a datagram successfully does not mean the status board accepted it;
confirming acceptance is handled elsewhere.
"""

import hashlib
import json
import os
import socket

__all__ = ["register", "current_alias", "disconnect"]

_MAX_ENDPOINT_BYTES = 103
_PERSON = b"ccc-sess"
_ERRORS = (OSError, ValueError, TypeError)


def _endpoint_bytes(endpoint):
    """Return the encoded endpoint if acceptable, else None."""
    if not isinstance(endpoint, str) or not endpoint.startswith("/"):
        return None
    if "\x00" in endpoint:
        return None
    raw = os.fsencode(endpoint)
    if not 1 <= len(raw) <= _MAX_ENDPOINT_BYTES:
        return None
    return raw


def _select_session():
    """Pick the session id; whitespace-only values are rejected."""
    session = os.getenv("CODEX_THREAD_ID") or os.getenv("CCC_SESSION_ID")
    if not session or not session.strip():
        return None
    return session


def _alias(endpoint):
    """Return the keyed alias of the current session, or None.

    May raise OSError, ValueError or TypeError; callers handle them.
    """
    raw_endpoint = _endpoint_bytes(endpoint)
    if raw_endpoint is None:
        return None
    session = _select_session()
    if session is None:
        return None
    key = hashlib.sha256(raw_endpoint).digest()
    return hashlib.blake2s(
        os.fsencode(session), key=key, digest_size=8, person=_PERSON
    ).hexdigest()


def _send(endpoint, kind, report_denied=False):
    """Send one ``{kind: alias}`` datagram for the current session."""
    try:
        alias = _alias(endpoint)
        if alias is None:
            return False
        payload = json.dumps(
            {kind: alias}, ensure_ascii=True, separators=(",", ":")
        ).encode("ascii")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sent = sock.sendto(payload, endpoint)
        return sent == len(payload)
    except PermissionError:
        if report_denied:
            raise
        return False
    except _ERRORS:
        return False


def register(endpoint, *, report_denied=False):
    """Send one presence datagram to ``endpoint``.

    Returns True only when the whole payload was sent in a single datagram.
    Only explicit setup may request propagation of permission errors.
    """
    return _send(endpoint, "presence", report_denied)


def current_alias(endpoint):
    """Return the current session's 16-char alias for ``endpoint`` or None.

    Uses the same validation as ``register``; nothing is sent. Any OSError,
    ValueError or TypeError results in None without logging.
    """
    try:
        return _alias(endpoint)
    except _ERRORS:
        return None


def disconnect(endpoint):
    """Send one disconnect datagram for the current session to ``endpoint``.

    Same rules as ``register``. True only means the whole payload was sent;
    it does not mean the status board accepted it.
    """
    return _send(endpoint, "disconnect")
