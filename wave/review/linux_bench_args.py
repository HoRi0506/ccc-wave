"""CCC orchestrator decision support."""


def command(lib64: bool, version: str = "3.10") -> list[str]:
    """Return the sandbox argv for the separately supplied Python driver."""
    if version not in ("3.10", "3.12"):
        raise ValueError("unsupported system Python")
    argv = [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop", "ALL",
        "--clearenv",
        "--setenv", "HOME", "/work",
        "--setenv", "PATH", "/usr/bin",
        "--ro-bind", f"/usr/bin/python{version}", f"/usr/bin/python{version}",
        "--ro-bind", f"/usr/lib/python{version}", f"/usr/lib/python{version}",
        "--ro-bind", "/lib", "/lib",
    ]
    if lib64:
        argv.extend(["--ro-bind", "/lib64", "/lib64"])
    argv.extend([
        "--ro-bind", ".", "/work",
        "--chdir", "/work",
        "--remount-ro", "/",
        "--",
        f"/usr/bin/python{version}", "-I", "-B", "-S", "-c",
    ])
    return argv
