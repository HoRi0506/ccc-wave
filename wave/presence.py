"""Setup session presence.

Optional, best-effort registration of the current agent session with a local
status board listening on a Unix datagram socket. Only a keyed, irreversible
alias of the session id is sent; the raw id and endpoint never leave.
"""

import hashlib
import json
import os
import socket

__all__ = ["register"]

_MAX_ENDPOINT_BYTES = 103
_PERSON = b"ccc-sess"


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


def register(endpoint):
    """Send one presence datagram to ``endpoint``.

    Returns True only when the whole payload was sent in a single datagram.
    Any OSError, ValueError or TypeError results in False without logging.
    """
    try:
        raw_endpoint = _endpoint_bytes(endpoint)
        if raw_endpoint is None:
            return False
        session = _select_session()
        if session is None:
            return False
        key = hashlib.sha256(raw_endpoint).digest()
        alias = hashlib.blake2s(
            os.fsencode(session), key=key, digest_size=8, person=_PERSON
        ).hexdigest()
        payload = json.dumps(
            {"presence": alias}, ensure_ascii=True, separators=(",", ":")
        ).encode("ascii")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sent = sock.sendto(payload, endpoint)
        return sent == len(payload)
    except (OSError, ValueError, TypeError):
        return False
