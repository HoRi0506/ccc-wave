"""Compare installed CLI diagnostics and registration without emitting private URLs."""
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acceptance.doctor_contract import missing
from acceptance.session_contract import classify


def check(binary):
    def call(*args):
        return subprocess.run([binary, *args], capture_output=True, text=True)

    doctor = call('doctor')
    board = call('dashboard')
    sessions = None
    if board.returncode == 0:
        result = call('csetup', 'sessions')
        if result.returncode == 0:
            sessions = json.loads(result.stdout)
    status = classify(board.returncode, board.stderr, sessions)
    absent = missing(doctor.stdout)
    print(json.dumps(dict(missing=absent, session=status, doctor_exit=doctor.returncode)))
    return not absent and status == 'connected' and doctor.returncode == 0


if __name__ == '__main__':
    sys.exit(0 if check(sys.argv[1]) else 1)
