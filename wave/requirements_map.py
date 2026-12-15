"""Map language.scan(root) data to tool IDs, no IO."""

import posixpath


def required(scan, pytest=False):
    """Return sorted, unique tool IDs inferred from exact keys and basenames."""
    languages = scan.get("languages", {})
    manifests = {
        posixpath.basename(path) for path in scan.get("build_files", [])
    }
    tools = set()

    if "python" in languages or manifests.intersection(
        {"pyproject.toml", "setup.py", "requirements.txt", "pytest.ini"}
    ):
        tools.update({"pyright", "python3"})
        if pytest or "pytest.ini" in manifests:
            tools.add("pytest")

    if "c" in languages or "cpp" in languages or "CMakeLists.txt" in manifests:
        tools.update({"clangd", "clang"})
    if "CMakeLists.txt" in manifests:
        tools.add("cmake")

    if "java" in languages or manifests.intersection(
        {"pom.xml", "build.gradle", "build.gradle.kts"}
    ):
        tools.update({"jdtls", "jdk"})
    if "pom.xml" in manifests:
        tools.add("maven")
    if manifests.intersection({"build.gradle", "build.gradle.kts"}):
        tools.add("gradle")

    if (
        "javascript" in languages
        or "typescript" in languages
        or manifests.intersection({"package.json", "tsconfig.json"})
    ):
        tools.update({"typescript-language-server", "node"})

    if "go" in languages or "go.mod" in manifests:
        tools.update({"gopls", "go"})

    if "rust" in languages or "Cargo.toml" in manifests:
        tools.update({"rust-analyzer", "cargo", "clippy"})

    return sorted(tools)
