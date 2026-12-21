"""CCC orchestrator decision support."""


def matches(item, expected_role, expected_request):
    """Return whether a decoded receipt matches the trusted approval request."""
    if type(item) is not dict:
        return False

    ordinal = item.get("ordinal")
    reply = item.get("reply")
    return (
        item.get("role") == expected_role
        and item.get("request") == expected_request
        and type(ordinal) is int
        and ordinal == 1
        and type(reply) is dict
        and reply == {"verdict": "pass", "findings": []}
    )
