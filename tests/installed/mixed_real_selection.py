"""Offline real-source selection audit. Accept local dbus and jni example directories."""
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'tests'))
from acceptance.selection_audit import missing


def audit(root, dbus, jni):
    from repo_map import command
    groups = [
        (ROOT/'wave/usage', 'provider_cache.py',
         ['call_cost.py', 'agent_cost.py', 'cache_writes.py', 'usage_totals.py']),
        (ROOT/'src', 'main.rs', ['runtime.rs','args.rs','doctor.rs','setup_health.rs']),
        (dbus, 'dbus-list.c', ['dbus-list.h','dbus-internals.h','dbus-mempool.h',
                               'dbus-threads-internal.h']),
        (dbus, 'dbus-init-win.cpp', ['dbus-sysdeps-win.h']),
        (jni, 'HelloWorld.java', ['HelloWorld.h']),
    ]
    names = []
    for directory, target, deps in groups:
        for name in [target, *deps]:
            (root/name).write_bytes((directory/name).read_bytes())
            names.append(name)
    summary = {}
    for _, target, deps in groups:
        candidates = [n for n in names if n != target]
        report = command([str(root),'2097152',target,'--',*candidates])
        absent = missing(deps, report['selected'])
        if absent or ('HelloWorld.java' not in report['uncertain']):
            raise ValueError((target, absent, report['uncertain']))
        summary[target] = dict(required=len(deps), missing=len(absent),
                               selected=len(report['selected']), total=len(names))
    return summary


if __name__ == '__main__':
    scripts, dbus, jni = [Path(p).resolve(strict=True) for p in sys.argv[1:]]
    sys.path[:0] = [str(scripts/'wave'),str(scripts)]
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(audit(Path(tmp).resolve(), dbus, jni)))
