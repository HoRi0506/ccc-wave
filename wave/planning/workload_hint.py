"""CCC orchestrator decision support."""


def recommend(size, file_count, input_bytes, predecessors, pinned):
    """Recommend a workload size without changing provider selection."""
    if pinned or size == "large":
        return size
    if file_count >= 4 or input_bytes >= 16384 or predecessors >= 2:
        return "large"
    return "small"


def resize(tasks, sources):
    """Size only unpinned tasks, before the assignment digest and plan review."""
    from plan import encode
    result = []
    for task in tasks:
        files = task['files'] + task.get('tests', []) + task.get('context', [])
        size = len(encode(task)) + sum(len(sources[name].encode()) for name in files)
        level = recommend(task['size'], len(files), size, len(task.get('depends_on', [])),
                          'provider' in task)
        result.append(dict(task, size=level))
    return result
