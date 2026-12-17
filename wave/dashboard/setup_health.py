"""Subscription status and current conversation check. No prompts or raw account output."""
from http.client import HTTPException
import json
import os
from pathlib import Path
import subprocess
import sys

if __name__ == '__main__':
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

from connection_action import action

try:
    import native_metrics
except ImportError:
    from usage import native_metrics


def _provider_bits(provider):
    if not isinstance(provider, dict):
        return 0
    return (1 | (2 if provider.get('subscription_reported') is True else 0)
            | (4 if provider.get('failure') is None else 0))


def _report_status(report):
    if not isinstance(report, dict):
        return False, False
    flags = (int(report.get('schema') == 'ccc.subscription-status.v1'),
             int(report.get('scope') == 'authentication_status_only'),
             int(report.get('model_calls') == 0))
    providers = tuple(_provider_bits(report.get(name)) for name in ('codex', 'claude'))
    expected = ((int(providers[0] == 7) | (int(providers[1] == 7) << 1))
                if all(flags) else 0)
    try:
        mask = native_metrics.call('ccc_setup_checks', *flags, *providers)
    except Exception:
        mask = None
    if type(mask) is not int or not 0 <= mask <= 3 or mask != expected:
        mask = expected
    return bool(mask & 1), bool(mask & 2)


def _ready_exit(codex_ok, claude_ok, model_ok, session_code):
    args = (codex_ok, claude_ok, model_ok, session_code)
    expected = 0 if (all(type(value) is int for value in args)
                     and args[:3] == (1, 1, 1) and session_code in (1, 2)) else 1
    try:
        result = native_metrics.call('ccc_setup_ready', *args)
    except Exception:
        result = None
    if type(result) is not int or result not in (0, 1) or result != expected:
        return expected
    return result


def subscriptions(engine):
    try:
        result = subprocess.run([engine, 'csetup', 'subscription-status'], cwd='/',
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=True)
        report = json.loads(result.stdout)
        return _report_status(report)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False, False


def connection():
    from dashboard import shared_viewer
    from board_health import probe, supported
    import presence
    from session_control import observe

    identity = (os.getenv('CODEX_THREAD_ID') or os.getenv('CCC_SESSION_ID') or '').strip()
    if not identity:
        return 'needs_session'
    if 'CCC_LIVE_SOCKET' in os.environ or os.getenv('CCC_LIVE_DEMO') == '1':
        return 'custom viewer; managed connection unconfirmed'
    try:
        viewer = shared_viewer(report_denied=True)
        state = 'offline'
        if viewer:
            if not supported(probe()):
                return 'incompatible or unavailable viewer'
            state = observe(viewer[0], presence.current_alias(viewer[1]))['current']
        if action(state, True, False) == 'ready':
            return 'connected'
        if action(state, True, False) != 'connect':
            return 'unconfirmed'
        print('Live Flow: '+state+'. Reconnecting this session once.', file=sys.stderr)
        viewer = shared_viewer(resume=True, report_denied=True)
        if not viewer or not supported(probe()):
            return 'viewer unavailable; check the installed dashboard and port'
        if not presence.register(viewer[1], report_denied=True):
            return 'session registration failed'
        state = observe(viewer[0], presence.current_alias(viewer[1]), 'connected')['current']
        return 'reconnected' if action(state, True, True) == 'ready' else 'unconfirmed'
    except PermissionError:
        return 'local access denied; retry in the original conversation with local access'
    except (HTTPException, OSError, ValueError, KeyError, subprocess.SubprocessError):
        return 'unconfirmed; check dashboard compatibility and local access'


def main():
    engine = Path(__file__).resolve().parents[2]/'target/ccc-build/debug/ccc-orchestrator'
    statuses = subscriptions(engine)
    for name, ok in zip(('codex','claude'), statuses):
        message = 'OK' if ok else 'unconfirmed; check CLI installation and subscription login'
        print(name+' subscription: '+message, file=sys.stderr)
    import codex_catalog
    model_ok = True
    try:
        model = codex_catalog.selected()
        evidence = 'local catalog' if codex_catalog.available() else 'catalog unavailable'
        print(f'Codex plan: {model} ({evidence}, access unverified)', file=sys.stderr)
    except (ValueError, OSError):
        print('Codex model unavailable. Check /model and worker-policy.json.', file=sys.stderr)
        model_ok = False
    status = connection()
    if status == 'needs_session':
        print('Run $csetup inside the original Codex conversation.', file=sys.stderr)
    print('Live Flow session: '+status, file=sys.stderr)
    session_code = {'connected': 1, 'reconnected': 2}.get(status, 0)
    return _ready_exit(int(statuses[0]), int(statuses[1]), int(model_ok), session_code)


if __name__ == '__main__':
    sys.exit(main())
