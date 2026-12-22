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


def _ready_rows(ids, deps):
    if type(ids) is not list or type(deps) is not list:
        return None
    if not 1 <= len(ids) <= 8 or len(deps) != len(ids):
        return None
    if any(type(node_id) is not str or not node_id for node_id in ids):
        return None
    if len(set(ids)) != len(ids):
        return None
    numbers = {node_id: i for i, node_id in enumerate(ids)}
    rows = []
    for node_deps in deps:
        if type(node_deps) is not list:
            return None
        if any(type(dep) is not str or dep not in numbers for dep in node_deps):
            return None
        if len(set(node_deps)) != len(node_deps):
            return None
        rows.append(sum(1 << numbers[dep] for dep in node_deps))
    return rows


def pack_rows(rows):
    """Pack up to 8 lane byte masks into (lo, hi), four little-endian bytes each."""
    lo = sum(row << (8 * i) for i, row in enumerate(rows[:4]))
    hi = sum(row << (8 * i) for i, row in enumerate(rows[4:]))
    return lo, hi


def _native(name, *args):
    """Return an exact native int, or None for an unavailable accelerator."""
    try:
        from native_metrics import call
        result = call(name, *args)
        return result if type(result) is int else None
    except Exception:
        # Optional acceleration: callers retain their Python fallback.
        return None


def _stage_levels(ids, rows, packed=None):
    """Accept a native plan only after checking depths against original rows."""
    lo, hi = pack_rows(rows) if packed is None else packed
    plan = _native('ccc_stage_plan', len(rows), lo, hi)
    if plan is None or not 0 <= plan < (1 << (4 * len(rows))):
        return None
    if rows and not any(rows):
        expected = ((1 << (4 * len(rows))) - 1) // 15
        return [list(ids)] if plan == expected else None
    depths = [(plan >> (4 * i)) & 0xf for i in range(len(rows))]
    for depth, row in zip(depths, rows):
        # The recurrence also excludes zero depths, cycles and depths above n.
        expected = 1 + max(
            (depths[i] for i in range(len(rows)) if row & (1 << i)),
            default=0,
        )
        if depth != expected:
            return None
    return [
        [node_id for node_id, depth in zip(ids, depths) if depth == stage]
        for stage in range(1, max(depths) + 1)
    ]


def _ready_mask(rows, done, packed=None):
    lo, hi = pack_rows(rows) if packed is None else packed
    mask = _native('ccc_ready', len(rows), lo, hi, done, 0)
    if mask is None:
        return None
    expected = sum(
        1 << i for i, row in enumerate(rows)
        if not done & (1 << i) and row & done == row
    )
    return mask if mask == expected else None


def _fallback_levels(ids, deps, rows=None, packed=None):
    """Group validated IDs and dependencies without repeating input validation."""
    done = set()
    levels = []
    while len(done) < len(ids):
        mask = None
        if rows is not None:
            completed = sum(1 << i for i, node_id in enumerate(ids) if node_id in done)
            mask = _ready_mask(rows, completed, packed)
        if mask is None:
            ready = [
                node_id
                for node_id, node_deps in zip(ids, deps)
                if node_id not in done and all(d in done for d in node_deps)
            ]
        else:
            ready = [node_id for i, node_id in enumerate(ids) if mask & (1 << i)]
        _require(len(ready) > 0, "dependency cycle")
        levels.append(ready)
        done.update(ready)
    return levels


def _levels(ids, deps):
    rows = _ready_rows(ids, deps)
    packed = pack_rows(rows) if rows is not None else None
    if rows is not None:
        planned = _stage_levels(ids, rows, packed)
        if planned is not None:
            return planned
    return _fallback_levels(ids, deps, rows, packed)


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
