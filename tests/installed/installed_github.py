"""Verify the internal commit skill and a local, offline Git round trip."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def test(binary, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'CCC_'))}
    env.update(HOME=str(folder), CODEX_HOME=str(folder/'.codex'), GIT_CONFIG_NOSYSTEM='1',
               GIT_CONFIG_GLOBAL=os.devnull, XDG_CONFIG_HOME=str(folder/'.config'))

    def run(*command):
        return subprocess.check_output(command, cwd=folder, env=env, text=True).strip()

    run(binary, 'setup')
    skill = folder/'.agents/skills/ccc'
    assert (skill/'github/SKILL.md').is_file()
    assert 'github/SKILL.md' in (skill/'portable.md').read_text()
    assert not (skill.parent/'ccc-github').exists()
    summary = 'health device 전송 전 최신 상태를 받아올 수 있도록 수정'
    result = json.loads(run(binary, 'wave', 'commit-subject', 'fix', summary))
    title = result['subject']
    assert title == 'fix: '+summary and result['model_calls'] == 0
    assert json.loads(run(binary, 'wave', 'check-commit', title)) == result
    for text in ('Refresh device status', '送信前に状態を更新', '恢复会话', 'استئناف الجلسة'):
        localized = json.loads(run(binary, 'wave', 'commit-subject', 'fix', text))
        assert localized == dict(subject='fix: '+text, model_calls=0)
        assert json.loads(run(binary, 'wave', 'check-commit', localized['subject'])) == localized
    assert not (folder/'.git').exists()
    run('git', 'init', '-q')
    (folder/'sample.txt').write_text('demo')
    run('git', 'add', '--', 'sample.txt')
    run('git', '-c', 'user.name=Example', '-c', 'user.email=test@example.invalid',
        'commit', '-q', '-m', title)
    assert run('git', 'log', '-1', '--format=%s') == title
    assert run('git', 'ls-files') == 'sample.txt'
    assert not run('git', 'remote')
    print('PASS internal skill and exact UTF-8 subject in an isolated Git repository')


if __name__ == '__main__':
    with TemporaryDirectory(dir='/private/tmp') as tmp:
        test(Path(sys.argv[1]).resolve(), Path(tmp))
