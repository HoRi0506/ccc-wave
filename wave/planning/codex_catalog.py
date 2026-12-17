"""Local catalog hints for new plans. Never probe an account or read auth files."""
from functools import lru_cache
import json
import os
from pathlib import Path
import stat
import time

from model_eligibility import choose


@lru_cache(maxsize=1)
def catalog(path, stamp):
    with path.open('rb') as stream:
        raw = stream.read(4194305)
    if len(raw) > 4194304:
        return None
    rows = json.loads(raw)['models']
    if not isinstance(rows, list) or not rows:
        return None
    result = {}
    for row in rows:
        if row.get('visibility') != 'list':
            continue
        slug = row['slug']
        if slug in result:
            return None
        result[slug] = tuple(level['effort'] for level in row['supported_reasoning_levels'])
    return result or None


def available():
    root = Path(os.getenv('CODEX_HOME') or Path.home()/'.codex')
    path = root/'models_cache.json'
    try:
        info = path.lstat()
        if (root.is_absolute() and stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and not info.st_mode & 0o022 and 0 <= time.time()-info.st_mtime <= 86400):
            return catalog(path, info.st_mtime_ns)
    except (AttributeError, KeyError, OSError, ValueError, TypeError, RecursionError):
        pass
    return None


def selected():
    import worker_policy
    preferred = None
    if os.path.lexists(worker_policy.PATH):
        policy = worker_policy.read_raw()
        if isinstance(policy, dict) and isinstance(policy.get('codex'), dict):
            preferred = policy['codex'].get('model')
    options = available()
    if options is None:
        options = {model: ('high', 'xhigh') for model in ('gpt-6.1-sol', 'gpt-6.2-sol')}
    model = choose(options, preferred)
    if not model:
        raise ValueError('Codex model unavailable in local catalog. Check /model, '
                         'worker-policy.json and login, then run $csetup and replan.')
    return model
