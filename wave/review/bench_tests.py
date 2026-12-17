"""Run approved Python package unittest modules only in a disposable macOS or Linux sandbox."""
import os
import sys
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from plan import digest, require
from bench_paths import module, validate_layout

PROFILE = """
(version 1)
(deny default)
(allow sysctl-read file-read-metadata)
(allow process-exec (subpath "/usr/bin") (subpath "/Library/Developer")
 (subpath "/Applications/Xcode.app"))
(allow file-read* file-map-executable
 (subpath "/usr") (subpath "/System") (subpath "/Library/Developer")
 (subpath "/Applications/Xcode.app") (subpath "/Library/Apple")
 (subpath "/private/var/db/dyld") (subpath (param "ROOT"))
 (literal "/") (literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random"))
(allow file-write* (literal "/dev/null"))
"""
DRIVER = """
import os, sys, unittest, resource, importlib
resource.setrlimit(resource.RLIMIT_CPU,(30,30))
sys.path.insert(0,os.getcwd())
suite = unittest.TestSuite()
for name in sys.argv[1:]:
    try:
        loaded = importlib.import_module(name)
        expected = os.path.abspath(name.replace('.', '/')+'.py')
        if os.path.realpath(loaded.__file__) != expected:
            sys.exit(21)
        cases = unittest.defaultTestLoader.loadTestsFromModule(loaded)
        if not cases.countTestCases():
            sys.exit(23)
        suite.addTests(cases)
    except Exception:
        sys.exit(21)
result = unittest.TestResult()
suite.run(result)
if not result.testsRun or result.skipped or result.expectedFailures:
    sys.exit(23)
if not result.wasSuccessful():
    sys.exit(21 if result.errors else 20)
sys.exit(42)
"""
OUTCOME = {42:'passed', 20:'assertion failed', 21:'import or test error', 23:'empty or skipped'}


def run(files, tests, stopped):
    require(not stopped(), 'stop requested')
    validate_layout(list(files))
    require(tests and all(name in files and Path(name).name.startswith('test_') for name in tests),
            'undeclared test module')
    with TemporaryDirectory(dir='/tmp' if sys.platform == 'linux' else '/private/tmp') as tmp:
        for name, body in files.items():
            target = Path(tmp)/name
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('xb') as stream:
                stream.write(body.encode())
        if sys.platform == 'linux':
            from linux_bench import launch
            args = launch(DRIVER)
        else:
            require(sys.platform == 'darwin', 'unsupported workbench platform')
            args = ['/usr/bin/sandbox-exec','-D','ROOT='+tmp,'-p',PROFILE,
                    '/usr/bin/python3','-I','-B','-S','-c',DRIVER]
        env = dict(HOME=tmp, PATH='/usr/bin:/bin')
        with subprocess.Popen(args+[module(name) for name in tests],cwd=tmp,env=env,
                              stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as child:
            try:
                while child.poll() is None:
                    require(not stopped(), 'stop requested')
                    try:
                        child.wait(timeout=.2)
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if child.poll() is None:
                    child.kill()
            require(child.returncode in OUTCOME, 'isolated unittest unavailable or interrupted')
            return OUTCOME[child.returncode]


def report(files, tests, outcome):
    require(outcome in OUTCOME.values(), 'invalid test result')
    return dict(inputs=digest([files,tests]), outcome=outcome)


def integrate(plan, originals, changes, stopped):
    files = dict(originals,**changes)
    tests = [name for task in plan['tasks'] for name in task['tests']]
    outcome = run(files, tests, stopped)
    return dict(state='verified' if outcome=='passed' else 'failed',
                bench=report(files,tests,outcome))


_ISOLATION_FAILURE = 'isolated unittest unavailable or interrupted'
_ISOLATION_HELP = ('Linux workbench isolation unavailable. Possible checks: bubblewrap is installed, '
                   'libseccomp2 is installed, unprivileged user namespaces are enabled, and the '
                   'Ubuntu 24.04 AppArmor policy permits bubblewrap. Contact your administrator, '
                   'then retry csetup.')


def restriction_hint():
    values = []
    for path in ('/proc/sys/kernel/apparmor_restrict_unprivileged_userns',
                 '/proc/sys/user/max_user_namespaces'):
        try:
            value = int(Path(path).read_text(encoding='utf-8').strip())
        except (OSError, ValueError):
            value = None
        values.append(value)
    restriction, quota = values
    if quota == 0 and restriction == 1:
        return ('A zero user namespace quota and restrictive AppArmor policy '
                'may prevent isolation.')
    if quota == 0:
        return 'A zero user namespace quota may prevent isolation.'
    if restriction == 1:
        return 'AppArmor policy may restrict unprivileged user namespaces.'
    if restriction == 0 and quota is not None and quota > 0:
        return 'These checks do not identify a blocking namespace policy.'
    return 'Namespace or AppArmor policy status is unknown or unreadable.'


def preflight():
    if sys.platform == 'linux':
        probe = 'import unittest\nclass Probe(unittest.TestCase):\n def test_ready(self): pass\n'
        try:
            outcome = run({'test_probe.py':probe}, ['test_probe.py'], lambda:False)
        except ValueError as error:
            if str(error) != _ISOLATION_FAILURE:
                raise
            raise ValueError(_ISOLATION_HELP + ' ' + restriction_hint()) from None
        require(outcome == 'passed', 'Linux workbench isolation unavailable')
