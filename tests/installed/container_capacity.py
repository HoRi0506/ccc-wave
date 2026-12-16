"""Opt-in probe for an isolated, disposable 256 MiB Linux container only.

Run with no network and a 256 MiB swap+memory ceiling, with the five memory
modules on PYTHONPATH. Each probe frees its own allocation. Never write limits.
"""
from pathlib import Path
import sys


def probe(mode):
    from cgroup_path import ancestors
    from memory_pressure import live_capacity

    groups = ancestors(Path('/proc/self/cgroup').read_text())
    if not groups or (groups[0] == '') != (mode == 'private'):
        raise ValueError('unexpected cgroup namespace')
    scope = Path('/sys/fs/cgroup') / groups[0]
    maximum = int((scope/'memory.max').read_text())
    if maximum != 256*1024*1024:
        raise ValueError('requires an isolated 256 MiB cgroup')
    trace = [live_capacity()]
    size = maximum - int((scope/'memory.current').read_text()) - 16*1024*1024
    if size <= 0:
        raise ValueError('insufficient free memory for probe')
    allocation = bytearray(size)
    trace.append(live_capacity())
    del allocation
    trace.append(live_capacity())
    print(mode, trace, flush=True)
    if trace != [2, 1, 2]:
        raise RuntimeError('unexpected parallel capacity')


if __name__ == '__main__':
    if sys.argv[1:] not in (['--disposable', 'private'], ['--disposable', 'host']):
        raise SystemExit('expected --disposable private|host')
    probe(sys.argv[2])
