"""CCC orchestrator decision support."""


def command(lib64: bool) -> list[str]:
    """Return the sandbox argv for the separately supplied Python driver."""
    argv = [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop", "ALL",
        "--clearenv",
        "--setenv", "HOME", "/work",
        "--setenv", "PATH", "/usr/bin",
        "--ro-bind", "/usr/bin/python3.10", "/usr/bin/python3.10",
        "--ro-bind", "/usr/lib/python3.10", "/usr/lib/python3.10",
        "--ro-bind", "/lib", "/lib",
    ]
    if lib64:
        argv.extend(["--ro-bind", "/lib64", "/lib64"])
    argv.extend([
        "--ro-bind", ".", "/work",
        "--chdir", "/work",
        "--remount-ro", "/",
        "--",
        "/usr/bin/python3.10", "-I", "-B", "-S", "-c",
    ])
    return argv
