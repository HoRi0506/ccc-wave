"""Exercise an offline Wave 0.0.8–0.0.14 to candidate upgrade in a fresh macOS home."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def exercise(home, old_binary, new_binary):
    base = home/'Library/Application Support/CCC'
    active = base/'wave/current'
    env = {k:v for k,v in os.environ.items() if not k.startswith('CCC_')}
    env.update(HOME=str(home), CODEX_THREAD_ID='local-upgrade-only')

    def install(binary):
        subprocess.run([binary, 'setup'], env=env, stdout=subprocess.DEVNULL, check=True)
        return active.resolve(strict=True)

    old = install(old_binary)
    version = subprocess.check_output([old_binary, '--version'], text=True).strip()
    assert version in ('ccc-wave 0.0.8', 'ccc-wave 0.0.9', 'ccc-wave 0.0.10', 'ccc-wave 0.0.11', 'ccc-wave 0.0.12', 'ccc-wave 0.0.13', 'ccc-wave 0.0.14')
    assert (old/'scripts/wave/pulse.py').is_file() == (version != 'ccc-wave 0.0.8')
    assert (old/'scripts/wave/grouping.py').exists() == (version in ('ccc-wave 0.0.10', 'ccc-wave 0.0.11', 'ccc-wave 0.0.12', 'ccc-wave 0.0.13', 'ccc-wave 0.0.14'))
    key = (base/'dashboard/key').read_bytes()
    config = (base/'dashboard/viewer').read_bytes()
    policy = base/'worker-policy.json'
    policy.write_text('{}\n')
    new = install(new_binary)
    assert policy.read_text() == '{}\n'
    assert old != new and (new/'scripts/wave/pulse.py').is_file()
    assert (new/'scripts/wave/grouping.py').is_file()
    candidate = subprocess.check_output([new_binary, '--version'], text=True).strip()
    assert (new/'.ccc-owned').read_text().strip() == candidate
    assert (new/'scripts/wave/final_focus.py').is_file()
    assert (base/'dashboard/key').read_bytes() == key
    assert (base/'dashboard/viewer').read_bytes() == config
    server = 'target/ccc-shared/ccc_dashboard'
    if version == 'ccc-wave 0.0.13':
        assert (new/'scripts/wave/context_preview.py').is_file()
        assert (new/'scripts/wave/worker_refs.py').is_file()
        assert not (old/'scripts/wave/context_preview.py').exists()
        assert (new/server).stat().st_size > 0
    else:
        assert (new/server).read_bytes() != (old/server).read_bytes()
    for name in ('ccc','csetup','cready','crdy','cgo','cclose'):
        skill = Path('.agents/skills')/name/'SKILL.md'
        assert (home/skill).resolve(strict=True) == (new/skill).resolve(strict=True)


if __name__ == '__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        exercise(Path(tmp), *sys.argv[1:])
    print('PASS offline upgrade preserves dashboard configuration and reconnects six skills')
