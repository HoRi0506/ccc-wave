"""Lose both the supervisor and its runner, then start a fresh CLI."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys


def lose_both(runner, scripts, args):
    wrapper = runner.with_name('watch_test.py')
    wrapper.write_text(
        'import sys, os\n'
        f'sys.path[:0] = {[str(scripts/"wave"),str(scripts)]!r}\n'
        'import ccc_preview, controller\n'
        f'ccc_preview.__file__ = {str(runner)!r}\n'
        "os.environ['TEST_WATCHER_PID'] = str(os.getpid())\n"
        "sys.exit(controller.main(['watch-finish-additions-trusted', *sys.argv[1:]]))\n")
    process = subprocess.run([sys.executable, '-EsB', str(wrapper), *args[1:]],
                             start_new_session=True, stdout=subprocess.PIPE)
    assert process.returncode == -signal.SIGKILL, process
    assert not (Path(args[1])/'finished.json').exists()
    recovered = subprocess.run([sys.executable, '-EsB', str(scripts/'ccc_preview.py'),
                                'wave', 'recover-combined', args[1]], stdout=subprocess.PIPE)
    result = json.loads(recovered.stdout)
    assert result['model_calls'] == 0
    return result
