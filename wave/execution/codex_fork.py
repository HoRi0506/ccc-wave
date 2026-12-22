"""Opt-in Codex fork transport; callers supply a trusted private cwd."""

import sys
from uuid import UUID

_REVIEW_ROLE = {'provider': 'codex', 'model': 'gpt-6.1-sol',
                'role': 'review', 'effort': 'xhigh'}


def _canonical_uuid(value):
    if not isinstance(value, str):
        return False
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def invoke(bundle, role, prompt, stopped, cwd, parent=None):
    """Explicitly opt in to a persistent session, or an ephemeral fork."""
    import cgo_peer as api

    try:
        provider = role['provider']
        model = role['model']
        kind = role['role']
        effort = role['effort']
    except KeyError as exc:
        raise ValueError('Missing required role field: {}'.format(exc.args[0])) from exc

    if provider != 'codex':
        raise ValueError('Provider must be codex')
    if model not in (api.WORKER, 'gpt-6.2-sol'):
        raise ValueError('Unsupported Codex model')
    if kind != 'work':
        raise ValueError('Role must be work')
    if not isinstance(effort, str) or effort not in ('medium', 'high', 'xhigh'):
        raise ValueError('Effort must be medium, high, or xhigh')
    return _run(api, bundle, role, prompt, stopped, cwd, parent)


def invoke_review(bundle, role, prompt, stopped, cwd, parent=None):
    """Narrow review entry: only the exact Codex reviewer role."""
    import cgo_peer as api

    if any(role.get(name) != value for name, value in _REVIEW_ROLE.items()):
        raise ValueError('Unsupported Codex review role')
    return _run(api, bundle, role, prompt, stopped, cwd, parent)


def _run(api, bundle, role, prompt, stopped, cwd, parent):
    """Execute an already authorized role."""
    model, effort = role['model'], role['effort']
    if not isinstance(cwd, str) or not cwd.strip():
        raise ValueError('cwd must be a nonempty string')
    if parent is not None and not _canonical_uuid(parent):
        raise ValueError('Parent must be a canonical lowercase UUID')

    exe = api.executable(bundle, 'codex')
    argv = [
        exe, 'exec', '--sandbox', 'read-only',
        '--ignore-user-config', '--skip-git-repo-check',
        '-m', model, '-c', f'model_reasoning_effort="{effort}"',
        '--json', '-',
    ]
    if parent is not None:
        argv[4:4] = ['fork', '--ephemeral']
        argv.insert(len(argv) - 1, parent)

    raw = api.execute(
        argv, prompt.decode(), cwd,
        cancelled=stopped, progress=api.heartbeat(role),
    )
    failure_signal = sys.modules.get('failure_signal')
    if failure_signal is not None:
        failure_signal.check(raw)

    session, reply = api.parse_codex(raw)
    if not _canonical_uuid(session):
        raise ValueError('Session must be a canonical lowercase UUID')
    if session == parent:
        raise ValueError('Fork session must differ from parent')
    if not isinstance(reply, dict):
        raise ValueError('Reply must be a dict')

    from fork_usage import incremental

    usage_raw = incremental(raw, session, parent)
    if usage_raw is not None:
        import cgo_usage

        cgo_usage.observe('codex', usage_raw)
    return session, reply
