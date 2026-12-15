"""Lane ordering and exit codes reported to the dashboard as integers."""


def _node_ids(nodes):
    if type(nodes) is not list or len(nodes) not in (1, 2):
        raise ValueError("nodes must be a list of 1 or 2 dicts")
    ids = []
    for node in nodes:
        if type(node) is not dict or "id" not in node:
            raise ValueError("each node must be a dict with an id")
        node_id = node["id"]
        if type(node_id) is not str or len(node_id) == 0:
            raise ValueError("node id must be a nonempty string")
        if node_id in ids:
            raise ValueError("duplicate node id")
        ids.append(node_id)
    return ids


def _levels(groups, ids):
    if type(groups) is not list or len(groups) == 0:
        raise ValueError("groups must be a nonempty list")
    seen = []
    for level in groups:
        if type(level) is not list or len(level) == 0:
            raise ValueError("each level must be a nonempty list")
        for item in level:
            if type(item) is not str:
                raise ValueError("level entries must be strings")
            if item not in ids:
                raise ValueError("unknown id in groups")
            if item in seen:
                raise ValueError("repeated id in groups")
            seen.append(item)
    if len(seen) != len(ids):
        raise ValueError("missing id in groups")
    return groups


def order_code(nodes, groups):
    ids = _node_ids(nodes)
    levels = _levels(groups, ids)
    if len(ids) == 1:
        if len(levels) == 1:
            return 0
        raise ValueError("unsupported shape")
    first, second = ids
    if len(levels) == 1 and len(levels[0]) == 2:
        return 0
    if len(levels) == 2 and len(levels[0]) == 1 and len(levels[1]) == 1:
        if levels[0][0] == first and levels[1][0] == second:
            return 1
        if levels[0][0] == second and levels[1][0] == first:
            return 2
    raise ValueError("unsupported shape")


def exit_code(recovered, remaining):
    if type(recovered) is not bool or type(remaining) is not bool:
        raise ValueError("recovered and remaining must be bools")
    if not recovered:
        return 0
    return 2 if remaining else 1
