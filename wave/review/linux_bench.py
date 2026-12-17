"""Ubuntu 22.04 / 24.04 Python workbench. Never dispatch a test outside Bubblewrap."""
from pathlib import Path

from linux_bench_args import command
from plan import require

# Install before enabling imports from /work. Bubblewrap's private network
# still has a loopback device. Deny creating sockets even on that device.
GUARD = """
import ctypes as c, errno, sys
def restrict():
    lib = c.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = c.c_void_p
    lib.seccomp_rule_add.argtypes = (c.c_void_p,c.c_uint,c.c_int,c.c_uint)
    lib.seccomp_load.argtypes = (c.c_void_p,)
    lib.seccomp_release.argtypes = (c.c_void_p,)
    ctx = lib.seccomp_init(0x7fff0000)
    if not ctx:
        sys.exit(90)
    try:
        for name in (b"socket", b"socketpair", b"io_uring_setup", b"unshare", b"setns"):
            nr = lib.seccomp_syscall_resolve_name(name)
            if nr < 0 or lib.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, nr, 0):
                sys.exit(90)
        if lib.seccomp_load(ctx):
            sys.exit(90)
    finally:
        lib.seccomp_release(ctx)
restrict()
"""


def launch(driver):
    require(Path('/usr/bin/bwrap').is_file(),
            'Python workbench requires bubblewrap on Ubuntu 22.04 / 24.04')
    binary = Path('/usr/bin/python3').resolve(strict=True)
    require(str(binary) in ('/usr/bin/python3.10', '/usr/bin/python3.12'),
            'workbench requires system Python 3.10 or 3.12')
    return command(Path('/lib64').is_dir(), binary.name[6:]) + [GUARD + driver]
