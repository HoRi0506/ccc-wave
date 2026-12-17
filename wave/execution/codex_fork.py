"""Opt-in Codex fork transport."""

import sys
import uuid


def _canonical_uuid(value):
    if not isinstance(value, str):
        raise ValueError("Session must be a canonical UUID string")
    try:
        parsed = uuid.UUID(value)
    except ValueError as exc:
        raise ValueError("Session must be a canonical UUID string") from exc
    if str(parsed) != value:
        raise ValueError("Session must be a canonical UUID string")
    return value


def invoke(bundle, role, prompt, stopped, cwd, parent=None):
    import cgo_peer as api

    if not isinstance(role, dict):
        raise ValueError("Codex transport requires a dictionary role")
    if role.get('provider') != 'codex':
        raise ValueError("Codex transport requires the codex provider")
    if role.get('model') not in (api.WORKER, 'gpt-6.2-sol'):
        raise ValueError("Unsupported Codex worker model")
    if role.get('role') != 'work':
        raise ValueError("Codex transport requires the work role")
    effort = role.get('effort')
    if not isinstance(effort, str) or not effort.strip():
        raise ValueError("Codex transport requires a non-empty effort string")
    if not isinstance(cwd, str) or not cwd.strip():
        raise ValueError("A trusted private caller directory is required")
    if parent is not None:
        _canonical_uuid(parent)

    exe = api.executable(bundle, 'codex')
    model = role['model']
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

    import cgo_usage

    cgo_usage.observe('codex', raw)
    session, reply = api.parse_codex(raw)
    _canonical_uuid(session)
    if session == parent:
        raise ValueError("Fork session must differ from its parent")
    if not isinstance(reply, dict):
        raise ValueError("Codex reply must be a dictionary")
    return session, reply
