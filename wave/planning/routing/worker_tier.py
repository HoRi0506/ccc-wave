"""Explicit lightweight routing for small, local v3 tasks."""
import logging
from pathlib import Path

from plan import encode, require
from sensitive_paths import has_sensitive_paths

_LOG = logging.getLogger(__name__)
_LIMIT = 12288
_LOCAL_KEYS = frozenset((
    'id', 'kind', 'size', 'done', 'depends_on', 'brief', 'skills',
    'provider', 'tier', 'files', 'tests', 'context', 'create', 'question',
))
_MODELS = {
    'codex': ('gpt-6.1-sol', 'gpt-6.1-terra', 'high'),
    'claude': ('claude-opus-5-6', 'claude-sonnet-5-6', 'medium'),
}


def validate(tasks, *, legacy=False):
    for task in tasks:
        if 'tier' in task:
            require(not legacy, 'task tier requires assignment v3')
            require(isinstance(task['tier'], str)
                    and task['tier'] in ('auto', 'standard'),
                    'invalid task tier')


def _simple(task, root):
    # Unknown extensions, including reviewed inputs, require standard routing.
    if (task.get('tier') != 'auto' or task.get('size') != 'small'
            or task.get('kind') not in ('implement', 'tests')
            or not task.keys() <= _LOCAL_KEYS
            or any(task.get(key) for key in
                   ('depends_on', 'create', 'tests', 'context'))):
        return False
    names = task.get('files')
    if (not isinstance(names, list) or not 1 <= len(names) <= 2
            or not all(isinstance(name, str) and name for name in names)):
        return False
    encoded = encode(task)
    total = len(encoded.encode('utf-8') if isinstance(encoded, str) else encoded)
    if total > _LIMIT:
        return False
    base = Path(root).resolve()
    paths = [(base / name).resolve() for name in names]
    if len(set(paths)) != len(paths):
        return False
    if has_sensitive_paths(names, base):
        return False
    for path in paths:
        if base not in path.parents or not path.is_file():
            return False
        with path.open('rb') as source:
            content = source.read(_LIMIT - total + 1)
        if not content:
            return False
        total += len(content)
        if total > _LIMIT:
            return False
    return True


def _matches(profile, model, effort):
    keys = [key for key in ('effort', 'reasoning_effort') if key in profile]
    return (profile.get('model') == model and bool(keys)
            and all(profile[key] == effort for key in keys))


def _available(model, effort):
    """Whether the catalog, dict[str, tuple[str, ...]] or None, lists the pair."""
    from codex_catalog import available
    try:
        catalog = available()
    except Exception as error:
        # The catalog is advisory: keep the standard worker, but say why.
        _LOG.warning('codex catalog unavailable, keeping standard worker: %r', error)
        return False
    if not isinstance(catalog, dict):
        return False
    efforts = catalog.get(model)
    return (isinstance(efforts, tuple)
            and all(isinstance(item, str) for item in efforts)
            and effort in efforts)


def apply(tasks, nodes, roles, root):
    require(len(tasks) == len(nodes) == len(roles), 'assignment length mismatch')
    for task, node, profiles in zip(tasks, nodes, roles):
        if not _simple(task, root):
            continue
        index = node['selected'] - 1
        candidate = node['candidates'][index]
        worker = candidate['worker']
        provider = worker['provider']
        if provider not in _MODELS:
            continue
        original, target, effort = _MODELS[provider]
        if (not _matches(worker, original, effort)
                or not _matches(profiles[0], original, effort)):
            continue
        if provider == 'codex' and not _available(target, effort):
            continue
        replacement = dict(candidate)
        replacement['worker'] = dict(worker, model=target)
        node['candidates'][index] = replacement
        profiles[0] = dict(profiles[0], model=target)
        node['reason'] += ', auto tier: lightweight worker ' + target
