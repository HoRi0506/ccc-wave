"""Read a local OS hint at dispatch boundaries, never during worker execution."""
from pathlib import Path
import sys

from memory_limit import capacity


def mac_level():
    import ctypes
    read = ctypes.CDLL(None).sysctlbyname
    value = ctypes.c_int()
    size = ctypes.c_size_t(ctypes.sizeof(value))
    status = read(b'kern.memorystatus_vm_pressure_level', ctypes.byref(value),
                  ctypes.byref(size), None, ctypes.c_size_t(0))
    if status == 0 and size.value == ctypes.sizeof(value):
        return value.value
    return None


def linux_memory(path):
    fields = {}
    with path.open(encoding='ascii') as stream:
        for line in stream:
            key, _, raw = line.partition(':')
            if key in ('MemAvailable', 'MemTotal'):
                number, unit = raw.split()
                if unit == 'kB':
                    fields[key] = int(number) * 1024
    return fields.get('MemAvailable'), fields.get('MemTotal')


def linux_capacity(host=Path('/proc/meminfo'), group=Path('/sys/fs/cgroup')):
    from container_memory import remaining
    try:
        if capacity(None, *linux_memory(host)) == 1:
            return 1
    except (OSError, ValueError):
        pass
    # Only the visible cgroup v2 root, not arbitrary paths from process metadata.
    values = [(group/name).read_text(encoding='ascii') for name in ('memory.max','memory.current')]
    return capacity(None, *remaining(*values))


def live_capacity():
    try:
        if sys.platform == 'darwin':
            return capacity(mac_level(), None, None)
        if sys.platform == 'linux':
            return linux_capacity()
    except (OSError, AttributeError, ValueError):
        pass
    return 2
