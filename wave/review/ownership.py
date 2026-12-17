"""Validate task ownership and result file coverage."""


def validate_owners(tasks, roles, files):
    if (not isinstance(tasks, list) or not tasks
            or not isinstance(roles, list) or len(tasks) != len(roles)
            or not isinstance(files, dict)):
        raise ValueError('invalid ownership inputs')
    owned = set()
    assignments = []
    for task, pair in zip(tasks, roles):
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                or not all(isinstance(role, dict) for role in pair)):
            raise ValueError('invalid role pair')
        first, second = pair[0].get('provider'), pair[1].get('provider')
        if not ((first == 'codex' and second == 'claude')
                or (first == 'claude' and second == 'codex')):
            raise ValueError('invalid role providers')
        if not isinstance(task, dict):
            raise ValueError('invalid task')
        paths = task.get('files')
        if (not isinstance(paths, list) or not paths
                or not all(isinstance(path, str) for path in paths)):
            raise ValueError('invalid task files')
        assigned = set(paths)
        if len(assigned) != len(paths) or owned.intersection(assigned):
            raise ValueError('duplicate file ownership')
        owned.update(assigned)
        assignments.append(assigned)
    returned = set(files)
    if not returned.issubset(owned):
        raise ValueError('unowned result files')
    if any(not returned.intersection(assigned) for assigned in assignments):
        raise ValueError('missing task result files')
