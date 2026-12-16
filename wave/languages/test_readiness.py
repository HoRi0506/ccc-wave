"""CCC orchestrator decision support."""


def gaps(groups, files):
    """Return missing root build requirements; advisory, not proof tests pass."""
    active_groups = set(groups)
    project_files = set(files)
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
