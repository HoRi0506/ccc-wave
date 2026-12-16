"""Inventory only. Never load build scripts or infer a passing test from a filename."""
from pathlib import Path
import re

from checks import GROUPS
from test_readiness import gaps

MANIFESTS = ('CMakeLists.txt', 'pom.xml', 'build.gradle', 'build.gradle.kts',
             'Cargo.toml', 'Cargo.lock', 'go.mod')


def inventory(root, groups, python_hint=None):
    manifests = [name for name in MANIFESTS
                 if not (root/name).is_symlink() and (root/name).is_file()]
    missing = gaps(groups, manifests)
    hints = []
    if 'native' in groups and 'CMakeLists.txt' in manifests:
        try:
            with (root/'CMakeLists.txt').open('rb') as stream:
                data = stream.read(65536)
        except OSError:
            data = b''
        if not re.search(rb'(?im)^\s*add_test\s*\(', data):
            hints.append('Check CTest registration including subdirectories')
    if 'python' in groups and python_hint is False:
        hints.append('Check Python test discovery')
    return dict(groups=sorted(groups), missing=missing, confirm=hints, tests_run=False)


def planned(plan):
    groups = {group for task in plan['tasks'] for name in task['files']
              for group, suffixes in GROUPS.items() if Path(name).suffix.lower() in suffixes}
    return inventory(Path(plan['root']), groups)


def require_mixed_tests(plan):
    if plan['mode'] != 'code' or plan.get('workbench'):
        return
    result = planned(plan)
    if len(result['groups']) > 1:
        # For these two groups CCC has only a syntax or build check without a manifest.
        blockers = sorted({'CMakeLists.txt', 'Java build'}.intersection(result['missing']))
        if blockers:
            raise ValueError('mixed project has only static checks for some files; '
                             'configure CTest or Java tests at the selected root: ' + ', '.join(blockers))
