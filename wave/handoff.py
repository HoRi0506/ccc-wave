"""Derive execution stages from a validated CCC assignment table."""


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _validate_count(count):
    _require(type(count) is int, "count must be an int")
    _require(count in (1, 2), "count must be 1 or 2")


def _validate_nodes(nodes, count):
    _require(type(nodes) is list, "nodes must be a list")
    _require(len(nodes) == count, "nodes length must equal count")
    ids = []
    deps = []
    for node in nodes:
        _require(type(node) is dict, "node must be a dict")
        _require("id" in node, "node id missing")
        _require("depends_on" in node, "node depends_on missing")
        node_id = node["id"]
        _require(type(node_id) is str, "node id must be a str")
        _require(len(node_id) > 0, "node id must be nonempty")
        _require(node_id not in ids, "duplicate node id")
        node_deps = node["depends_on"]
        _require(type(node_deps) is list, "depends_on must be a list")
        seen = []
        for dep in node_deps:
            _require(type(dep) is str, "dependency must be a str")
            _require(dep not in seen, "duplicate dependency")
            seen.append(dep)
        ids.append(node_id)
        deps.append(seen)
    for node_id, node_deps in zip(ids, deps):
        for dep in node_deps:
            _require(dep in ids, "unknown dependency")
            _require(dep != node_id, "self dependency")
    return ids, deps


def _levels(ids, deps):
    done = set()
    levels = []
    while len(done) < len(ids):
        ready = [
            node_id
            for node_id, node_deps in zip(ids, deps)
            if node_id not in done and all(d in done for d in node_deps)
        ]
        _require(len(ready) > 0, "dependency cycle")
        levels.append(ready)
        done.update(ready)
    return levels


def _validate_groups(groups, levels):
    _require(type(groups) is list, "groups must be a list")
    for group in groups:
        _require(type(group) is list, "group must be a list")
        _require(len(group) > 0, "group must be nonempty")
        for item in group:
            _require(type(item) is str, "group entry must be a str")
    _require(groups == levels, "groups do not match topological levels")


def stages(table, count):
    """Return lists of 1-based lane numbers in execution order."""
    if table is None or type(count) is not int or not 3 <= count <= 8:
        _validate_count(count)
    if table is None:
        return [list(range(1, count + 1))]
    _require(type(table) is dict, "table must be a dict")
    _require("nodes" in table, "nodes missing")
    _require("groups" in table, "groups missing")
    ids, deps = _validate_nodes(table["nodes"], count)
    levels = _levels(ids, deps)
    _validate_groups(table["groups"], levels)
    lane = {node_id: index + 1 for index, node_id in enumerate(ids)}
    return [[lane[node_id] for node_id in level] for level in levels]


def predecessors(nodes):
    """Convert already validated task IDs to direct, 1-based lane dependencies."""
    numbers = {node['id']: i for i, node in enumerate(nodes, 1)}
    return {i: tuple(numbers[key] for key in node.get('depends_on', []))
            for i, node in enumerate(nodes, 1)}
