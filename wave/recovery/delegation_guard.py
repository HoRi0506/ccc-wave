"""CCC orchestrator decision support."""


def route(state: str) -> dict:
    """Return routing guidance without granting implementation authority."""
    actions = {
        "revise": "replan_with_odyssey",
        "rejected": "replan_with_odyssey",
        "failed": "collect_then_replan",
        "sinking": "collect_then_replan",
        "anchor": "collect_then_replan",
        "ready": "dispatch_workers",
        "verified": "inspect_verified_artifacts",
    }
    return {
        "orchestrator_implementation": False,
        "direct_apply": False,
        "next_action": actions.get(state, "hold"),
    }
