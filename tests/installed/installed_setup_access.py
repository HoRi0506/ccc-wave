"""Check setup with restricted PATH, unsupported desktop launcher and denied viewer."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def check(binary, home):
    desktop = home/'desktop'
    native = home/'.codex/packages/standalone/releases/test/bin/codex'
    native.parent.mkdir(parents=True)
    desktop.mkdir()
    marker = home/'unwanted'
    (desktop/'codex').write_text('#!/bin/sh\ntouch "$HOME/unwanted"\nexit 1\n')
    (desktop/'codex').chmod(0o700)
    native.write_text('#!/bin/sh\necho "codex-cli 0.177.4"\n')
    native.chmod(0o700)
    env = dict(HOME=str(home), PATH=f'{desktop}:/usr/bin:/bin', CODEX_THREAD_ID='scope')
    base = home/'Library/Application Support/CCC'
    root = base/'wave/current'
    flag = base/'diagnostics.enabled'
    log = base/'diagnostics.jsonl'

    def run(*args, ok=True):
        result = subprocess.run(args, env=env, capture_output=True, text=True)
        assert (result.returncode == 0) == ok, (args, result.returncode, result.stderr)
        return result.stdout + result.stderr

    assert 'Diagnostics: off' in run(binary,'setup')
    assert 'Diagnostics: off' in run(binary,'csetup','logging')
    assert not flag.exists() and not log.exists()
    guide = (home/'.agents/skills/csetup/SKILL.md').read_text()
    assert '.local/ccc-wave/bin/ccc-wave' in guide
    engine = root/'target/ccc-build/debug/ccc-orchestrator'
    command = [engine,'csetup','cli-path','codex']
    env['PATH'] += ':' + str(native.parent)
    assert str(native) in run(*command)
    assert 'codex: OK' in run(binary,'doctor',ok=False)
    env['CCC_CODEX_BIN'] = str(desktop/'codex')
    assert 'setup:cli-location' in run(*command,ok=False)
    assert not marker.exists()
    dashboard = base/'dashboard'
    dashboard.chmod(0)
    try:
        detail = run(binary,'dashboard',ok=False)
        assert 'dashboard-access-denied' in detail and 'http://' not in detail, detail
        assert 'unscoped' in run(binary,'csetup','scope')
    finally:
        dashboard.chmod(0o700)
    assert not log.exists()
    assert 'Diagnostics: on' in run(binary,'setup','--logging','on')
    assert 'Diagnostics: on' in run(binary,'setup')
    assert 'Diagnostics: off' in run(binary,'setup','--logging','off')
    assert not flag.exists()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as name:
        check(Path(sys.argv[1]).resolve(), Path(name).resolve())
    print('PASS restricted PATH, trusted fallback, explicit override, dashboard denial, logging defaults')
