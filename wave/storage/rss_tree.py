"""CCC local resource policy."""


def tree_rss(rows, root):
    """Return RSS bytes of root plus all descendants, or None if root is absent.

    rows is a list of (pid, ppid, rss_kib) triples from one ps snapshot.
    Each process is counted once, so cycles and row order do not matter.
    Runs iteratively in O(n).
    """
    rss_by_pid = {}
    children_by_pid = {}
    for pid, ppid, rss_kib in rows:
        rss_by_pid[pid] = rss_kib
        children_by_pid.setdefault(ppid, []).append(pid)

    if root not in rss_by_pid:
        return None

    visited = {root}
    pending = [root]
    total_kib = 0
    while pending:
        pid = pending.pop()
        total_kib += rss_by_pid[pid]
        for child in children_by_pid.get(pid, ()):
            if child not in visited:
                visited.add(child)
                pending.append(child)

    return total_kib * 1024
