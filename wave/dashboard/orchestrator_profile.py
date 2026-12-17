"""Read only the active Codex thread's latest turn metadata for display."""
import json
import os
from pathlib import Path
import stat
from uuid import UUID

MODELS = {'gpt-6.1-sol', 'gpt-6.2-sol', 'gpt-6.3-astra', 'gpt-6.2', 'gpt-6.1', 'gpt-6.3', 'gpt-6'}
EFFORTS = {'none', 'minimal', 'low', 'medium', 'high', 'xhigh'}
MAX_TAIL = 8 * 1024 * 1024


def _label(value, allowed):
    return value if isinstance(value, str) and value in allowed else 'unknown'


def _latest(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            return None
        start = max(0, info.st_size - MAX_TAIL)
        stream.seek(start)
        tail = stream.read(MAX_TAIL)
    # Avoid parsing unrelated messages or returning any unvalidated text.
    end = len(tail)
    while end > 0:
        pos = tail.rfind(b'\n', 0, end) + 1
        if not pos and start:
            break
        if b'"turn_context"' in tail[pos:min(end, pos+160)]:
            entry = json.loads(tail[pos:end])
            if isinstance(entry, dict) and entry.get('type') == 'turn_context':
                data = entry.get('payload')
                if not isinstance(data, dict):
                    return None
                model = _label(data.get('model'), MODELS)
                effort = _label(data.get('effort'), EFFORTS)
                return None if model == effort == 'unknown' else [model, effort]
        end = pos - 1
    return None


def current():
    thread = os.environ.get('CODEX_THREAD_ID')
    if not thread:
        return None
    try:
        if str(UUID(thread)) != thread:
            return None
        root = Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex')/'sessions'
        if not root.is_absolute() or root.is_symlink():
            return None
        paths = list(root.glob('*/*/*/rollout-*-'+thread+'.jsonl'))
        if len(paths) != 1 or any(p.is_symlink() for p in list(paths[0].parents)[:3]):
            return None
        return _latest(paths[0])
    except (OSError, ValueError, RecursionError):
        return None
