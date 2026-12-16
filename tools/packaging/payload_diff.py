"""Compare expected and packaged digests."""


def compare(expected, actual):
    """Return sorted missing, changed, and extra paths without modifying inputs."""
    return {
        "missing": sorted(path for path in expected if path not in actual),
        "changed": sorted(
            path for path in expected
            if path in actual and expected[path] != actual[path]
        ),
        "extra": sorted(path for path in actual if path not in expected),
    }
