def paired(rows) -> bool:
    """Check ordered work/review pairs from opposite supported providers."""
    task_states = {}
    for stage, provider, task in rows:
        if provider not in ("codex", "claude"):
            return False
        if stage == "work":
            if task in task_states:
                return False
            task_states[task] = provider
        elif stage == "review":
            if task not in task_states:
                return False
            work_provider = task_states[task]
            if work_provider is None or work_provider == provider:
                return False
            task_states[task] = None
        else:
            return False
    return bool(task_states) and all(
        state is None for state in task_states.values()
    )
