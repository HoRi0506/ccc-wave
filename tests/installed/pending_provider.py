"""Drive real process lifecycle counters for the pending-lane crash fixture."""
import subprocess
import sys


def exchange():
    from child_watch import launch, sent
    cmd = [sys.executable, '-I', '-c', 'assert input() == "fixture"']
    with launch(cmd, stdin=subprocess.PIPE, start_new_session=True) as proc:
        proc.stdin.write(b'fixture\n')
        proc.stdin.flush()
        sent()
        proc.communicate()
        assert proc.returncode == 0
