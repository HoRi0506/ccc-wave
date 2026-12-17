"""Scalar handoff decisions with Python-owned I/O and recovery cleanup."""

START = 0
LOCK_VIEWER = 1
CURRENT_SERVER = 2
IDLE_SAVED = 3
OWNER_STATE = 4
RETIRE = 5
PROBE_OLD = 6
RECOVER_NEW = 7
RESTORE_ALIASES = 8
DONE = 9
DEFER = 10

_NEXT = {
    START: LOCK_VIEWER,
    LOCK_VIEWER: CURRENT_SERVER,
    CURRENT_SERVER: IDLE_SAVED,
    IDLE_SAVED: OWNER_STATE,
    OWNER_STATE: RETIRE,
    RETIRE: PROBE_OLD,
    RECOVER_NEW: RESTORE_ALIASES,
    RESTORE_ALIASES: DONE,
}


def _pure(step, outcome, count):
    """Equivalent transition for unavailable or invalid native decisions."""
    if outcome not in (0, 1):
        return -1
    if step == PROBE_OLD:
        if not 0 <= count < 100:
            return -1
        if outcome:
            return RECOVER_NEW
        return PROBE_OLD if count < 99 else DEFER
    if count != 0 or step not in _NEXT or (step == START and not outcome):
        return -1
    return _NEXT[step] if outcome else DEFER


def _native(step, outcome, count):
    # Source layout uses usage/; installed scripts are flattened siblings.
    try:
        from usage.native_metrics import call
    except ImportError:
        try:
            from native_metrics import call
        except ImportError:
            return None
    return call('ccc_handoff', step, outcome, count)


def _advance(step, outcome, count=0):
    outcome = int(bool(outcome))
    expected = _pure(step, outcome, count)
    try:
        result = _native(step, outcome, count)
    except Exception:
        result = None
    # Validate the exact edge, not just membership in the action codes. A
    # failed native decision resumes here, never by restarting any I/O.
    if type(result) is int and result == expected:
        return result
    return expected


def _recover(old, endpoint, address, state, io):
    dashboard = io.dashboard
    key_path = str(io.Path.home().joinpath(*dashboard.SHARED_PARTS, 'key'))
    try:
        step = _advance(RECOVER_NEW, dashboard._recover(
            endpoint, address.fragment, key_path))
        if step == DEFER:
            return False
        io.restore_aliases(state, endpoint)
        return _advance(RESTORE_ALIASES, True) == DONE
    finally:
        # This applies to false recovery results and raised recovery/alias
        # exceptions alike. Do not route cleanup through native availability.
        if dashboard._probe(endpoint) != 'live':
            dashboard.SERVER = old
            dashboard._recover(endpoint, address.fragment, key_path)


def run(fd, old, viewer, pid, io):
    """Execute each action once; retry only the original old-socket probe."""
    url, endpoint = viewer
    address = io.urlsplit(url)
    dashboard = io.dashboard
    step = _advance(START, True)
    count = 0
    state = None
    while True:
        if step == LOCK_VIEWER:
            ok = not (not dashboard._lock(fd) or
                      dashboard.shared_viewer() != viewer)
        elif step == CURRENT_SERVER:
            root = io.SCRIPTS.parent
            ok = not ((root.parent / 'current').resolve() != root or
                      not dashboard._server())
        elif step == IDLE_SAVED:
            state = io.idle(url, False)
            ok = state is not None and io.saved(fd, address.fragment, state)
        elif step == OWNER_STATE:
            ok = not (io.owner(old, endpoint, address.port) != pid or
                      io.idle(url, False) != state)
        elif step == RETIRE:
            if io.sys.platform == 'linux':
                from linux_listener import retire
                retire(pid, old, endpoint, address.port)
            else:
                io.os.kill(pid, io.signal.SIGTERM)
            ok = True
        elif step == PROBE_OLD:
            gone = dashboard._probe(endpoint) != 'live'
            if not gone:
                io.time.sleep(.02)
            step = _advance(PROBE_OLD, gone, count)
            count += 1
            continue
        elif step == RECOVER_NEW:
            return _recover(old, endpoint, address, state, io)
        elif step == DEFER:
            return False
        else:
            raise ValueError('invalid handoff action')
        step = _advance(step, ok)
