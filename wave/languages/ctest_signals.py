"""CCC orchestrator decision support."""

_HINTS_BY_COMMAND = {
    "add_test": "direct",
    "gtest_discover_tests": "dynamic",
    "gtest_add_tests": "dynamic",
    "catch_discover_tests": "dynamic",
    "enable_testing": "enabled",
    "add_subdirectory": "nested",
}


def classify(commands):
    """Return sorted unique CTest hints for lower-case CMake command names.

    Hints: direct (add_test), dynamic (gtest/catch discovery), enabled
    (enable_testing), nested (add_subdirectory). Other names are ignored.
    The input is not mutated.
    """
    hints = {_HINTS_BY_COMMAND[name] for name in commands if name in _HINTS_BY_COMMAND}
    return sorted(hints)
