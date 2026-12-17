"""CCC orchestrator decision support."""

_GROUP_BITS = (("native", 1), ("java", 2), ("rust", 4), ("go", 8))
_JAVA_BUILDS = ("pom.xml", "build.gradle", "build.gradle.kts")
_MISSING_BITS = ((1, "CMakeLists.txt"), (2, "Java build"), (4, "Cargo.toml"),
                 (8, "Cargo.lock"), (16, "go.mod"))
_NATIVE_CALL = None


def _native(name, *args):
    """Return an exact int from the optional native bridge, else None."""
    global _NATIVE_CALL
    if _NATIVE_CALL is None:
        try:
            from native_metrics import call
        except Exception:
            call = False
        _NATIVE_CALL = call
    if not _NATIVE_CALL:
        return None
    try:
        result = _NATIVE_CALL(name, *args)
    except Exception:
        return None
    return result if type(result) is int else None


def _plain(values):
    return all(type(value) is str for value in values)


def _native_gaps(active_groups, project_files):
    if not (_plain(active_groups) and _plain(project_files)):
        return None
    group_mask = sum(bit for name, bit in _GROUP_BITS if name in active_groups)
    file_mask = 0
    if "CMakeLists.txt" in project_files:
        file_mask |= 1
    if any(name in project_files for name in _JAVA_BUILDS):
        file_mask |= 2
    for name, bit in (("Cargo.toml", 4), ("Cargo.lock", 8), ("go.mod", 16)):
        if name in project_files:
            file_mask |= bit
    result = _native("ccc_gaps", group_mask, file_mask)
    if result is None or result < 0 or result & ~31:
        return None
    return sorted(label for bit, label in _MISSING_BITS if result & bit)


def gaps(groups, files):
    """Return missing root build requirements; advisory, not proof tests pass."""
    active_groups = set(groups)
    project_files = set(files)
    native = _native_gaps(active_groups, project_files)
    if native is not None:
        return native
    missing = set()

    if "native" in active_groups and "CMakeLists.txt" not in project_files:
        missing.add("CMakeLists.txt")

    java_builds = {"pom.xml", "build.gradle", "build.gradle.kts"}
    if "java" in active_groups and not java_builds.intersection(project_files):
        missing.add("Java build")

    if "rust" in active_groups:
        for requirement in ("Cargo.toml", "Cargo.lock"):
            if requirement not in project_files:
                missing.add(requirement)

    if "go" in active_groups and "go.mod" not in project_files:
        missing.add("go.mod")

    return sorted(missing)
