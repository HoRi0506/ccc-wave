"""CCC orchestrator decision support."""


def focus(tasks, lane):
    """Return the selected lane and a copy of its task files."""
    task_count = len(tasks)
    if type(lane) is not int or not 1 <= lane <= task_count:
        return None
    return dict(lane=lane, task_count=task_count, files=tasks[lane - 1]['files'][:])
