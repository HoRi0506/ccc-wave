"""Run one Rust-selected CLI route under the build lease; argv is route then args."""
import os
import sys
from pathlib import Path

BUILD = Path(__file__).resolve().parents[2]
SCRIPTS = BUILD / 'scripts'
WAVE = SCRIPTS / 'wave'
TOOL_ANNOUNCE = ('select', 'tools')


def announce(viewer):
    if viewer and 'CCC_LIVE_SOCKET' not in os.environ and os.getenv('CCC_LIVE_DEMO') != '1':
        import presence
        presence.register(viewer[1])


def existing_viewer(resume=False):
    try:
        from dashboard import shared_viewer
        if 'CCC_LIVE_SOCKET' in os.environ or os.environ.get('CCC_LIVE_DEMO') == '1':
            resume = False
        return shared_viewer(resume=resume)
    except Exception:
        return None


def run_storage(args):
    import storage_settings
    return storage_settings.main(args)


def run_sessions(args):
    import session_control
    return session_control.main(existing_viewer(resume=True), False)


def run_close(args):
    import session_control
    return session_control.main(existing_viewer(resume=True), True)


def run_tools(args):
    import tool_setup
    status = tool_setup.main(args)
    if status == 0 and args[0] in TOOL_ANNOUNCE:
        announce(existing_viewer())
    return status


def run_wave(args):
    import session_scope
    try:
        session_scope.guard_legacy(['wave', *args])
    except (ValueError, OSError):
        print('anchor: check csetup scope before using legacy commands', file=sys.stderr)
        return 2
    import controller
    return controller.main(args)


ROUTES = {
    'storage': (run_storage, None),
    'sessions': (run_sessions, 0),
    'cclose': (run_close, 0),
    'tools': (run_tools, -1),
    'wave': (run_wave, None),
}


def valid(arity, args):
    if arity is None:
        return True
    if arity < 0:
        return len(args) > 0
    return len(args) == arity


def main(argv):
    os.environ.pop('CCC_AUTO_VIEW_ENDPOINT', None)
    import session_scope  # noqa: F401  (preserve original import order)
    if os.environ.get('CODEX_THREAD_ID'):
        os.environ['CCC_SESSION_ID'] = os.environ['CODEX_THREAD_ID']
    entry = ROUTES.get(argv[0]) if argv else None
    if entry is None or not valid(entry[1], argv[1:]):
        print('anchor: unknown entry route', file=sys.stderr)
        return 2
    return entry[0](argv[1:])


if __name__ == '__main__':
    sys.path[:0] = [str(WAVE), str(SCRIPTS)]
    from build_lease import acquire
    try:
        lease = acquire(BUILD)
    except BlockingIOError:
        sys.exit('CCC is replacing this build. Retry from the current installation.')
    with lease:
        raise SystemExit(main(sys.argv[1:]))
