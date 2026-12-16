"""Bind package sources to individual workbench lanes before the first call."""
import os
from pathlib import Path

from bench_paths import validate_layout
from plan import require, source


def names(task):
    tests = task['tests']
    context = task.get('context', [])
    require(isinstance(tests,list) and 1 <= len(tests) <= 4, 'declare unittest modules')
    require(isinstance(context,list) and len(context) <= 16, 'invalid context')
    paths = task['files'] + tests + context
    validate_layout(paths)
    for name in paths:
        base = Path(name).name
        require(base.startswith('test_') == (name in tests), 'test scope')
        require(base != '__init__.py' or name in context, 'read-only package initializer')
    return paths


def check_packages(root, paths):
    # Never silently synthesize an empty package or include undeclared code.
    for name in paths:
        for parent in Path(name).parents:
            if not parent.parts:
                break
            init = parent/'__init__.py'
            if os.path.lexists(root/init):
                require(str(init) in paths, 'declare package __init__.py in context')


def collect(root, tasks):
    originals = {}
    shared = set()
    owners = set()
    for task in tasks:
        paths = names(task)
        context = set(task.get('context', []))
        for name in paths:
            if name in originals:
                require(name in shared and name in context, 'overlapping lane files')
                continue
            body = source(root,name)
            info = (root/name).stat()
            identity = (info.st_dev,info.st_ino)
            require(identity not in owners, 'aliased module')
            owners.add(identity)
            originals[name] = body
        check_packages(root,paths)
        shared.update(context)
    validate_layout(list(originals))
    return originals
