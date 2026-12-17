"""CCC orchestrator decision support.

Classify CLI failure diagnostics into fixed labels.
"""

MODEL_UNAVAILABLE_MARKERS = (
    "model_not_found",
    "model not found",
    "model is not supported",
)

LOGIN_REQUIRED_MARKERS = (
    "token_expired",
    "authentication_error",
    "please log in",
    "refresh_token_reused",
)


def classify(text):
    """Return a fixed failure label for CLI diagnostics, or None.

    Matching is case-insensitive substring search. Model unavailability
    takes precedence over login requirements. Raw text is never returned.
    """
    lowered = text.lower()
    if any(marker in lowered for marker in MODEL_UNAVAILABLE_MARKERS):
        return "model_unavailable"
    if any(marker in lowered for marker in LOGIN_REQUIRED_MARKERS):
        return "login_required"
    return None


def check(raw):
    """Inspect failed events only. A successful answer may discuss errors."""
    import json
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(event, dict) and (event.get('type') in ('error', 'turn.failed')
                                        or event.get('is_error') is True):
            reason = classify(line.decode(errors='replace'))
            if reason:
                raise ValueError(reason)


def report(error, role, stage):
    import sys
    reason = str(error)
    if reason not in ('model_unavailable', 'login_required'):
        return
    provider = role['provider']
    advice = 'check /model and worker-policy.json'
    if reason == 'login_required':
        from pathlib import Path
        from setup_health import subscriptions
        engine = Path(__file__).resolve().parents[2]/'target/ccc-build/debug/ccc-orchestrator'
        ok = subscriptions(engine)[int(provider == 'claude')]
        advice = 'login status rechecked' if ok else 'sign in again'
    print(f"{provider} {role['model']} {stage}: {reason}. {advice}, then $csetup and replan. "
          "No automatic model retry.", file=sys.stderr)
