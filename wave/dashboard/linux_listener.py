"""Identify the managed Linux viewer through its two independent listeners."""
import os
from pathlib import Path
import signal


def owner(server, endpoint, port):
    address = f'0100007F:{port:04X}'
    rows = [line.split() for line in Path('/proc/net/tcp').read_text().splitlines()[1:]]
    tcp, = [row[9] for row in rows if row[1] == address and row[3] == '0A']
    unix = [line.split(maxsplit=7) for line in Path('/proc/net/unix').read_bytes().splitlines()]
    local, = [row[6].decode() for row in unix if len(row)==8 and row[7]==os.fsencode(endpoint)]
    sockets = {'socket:['+tcp+']', 'socket:['+local+']'}
    command = [os.fsencode(server), os.fsencode(Path(endpoint).parent)]
    for root in Path('/proc').iterdir():
        if not root.name.isdecimal() or int(root.name) <= 1:
            continue
        try:
            if (root.stat().st_uid != os.getuid() or os.readlink(root/'exe') != str(server)
                    or not (root/'exe').samefile(server)):
                continue
            args = (root/'cmdline').read_bytes().split(b'\0')
            if args not in (command+[b''], command+[b'--restore', b'']):
                continue
            if sockets <= {os.readlink(fd) for fd in (root/'fd').iterdir()}:
                return int(root.name)
        except OSError:
            continue
    raise ValueError('unconfirmed viewer listener')


def retire(pid, server, endpoint, port):
    fd = os.pidfd_open(pid)
    try:
        if owner(server, endpoint, port) != pid:
            raise ValueError('viewer changed')
        signal.pidfd_send_signal(fd, signal.SIGTERM)
    finally:
        os.close(fd)
