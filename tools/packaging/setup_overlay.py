"""Refresh explicit setup handling in the embedded preview without changing auto-connect."""


def replace_once(text, old, new):
    if new in text:
        return text
    if text.count(old) != 1:
        raise ValueError('Unexpected setup seed: ' + old.splitlines()[0])
    return text.replace(old, new)


def apply(items, script):
    key = 'payload/scripts/dashboard.py'
    data, mode = items[key]
    source = replace_once(data.decode(),
        'def shared_viewer(*, resume=False, expected_endpoint=None):',
        'def shared_viewer(*, resume=False, expected_endpoint=None, report_denied=False):')
    source = replace_once(source, '    except (OSError, ValueError, subprocess.SubprocessError):',
        '''    except PermissionError:
        if report_denied:
            raise
        return None
    except (OSError, ValueError, subprocess.SubprocessError):''')
    items[key] = source.encode(), mode
    return replace_once(script, """        viewer = existing_viewer(resume=True)
        if viewer is None:
            print('ccc-preview:existing-dashboard-unavailable', file=sys.stderr)
            return 1
        announce(viewer)""", """        import setup_viewer
        viewer = setup_viewer.connect()
        if viewer is None:
            return 1""")



def defaults(manager):
    """Unset stale opt-in only for a new install. Keep explicit choices across upgrades."""
    return replace_once(manager,
        b"    configure(args.logging)\n    print('Ready.",
        b"    configure('off' if not current and args.logging is None else args.logging)\n    print('Ready.")


def protect_manager(manager):
    """Lock every removal target before the installer changes links."""
    manager = replace_once(manager, b"    owned = list(links())", b"""    owned = list(links())
    from contextlib import ExitStack
    source = HERE/'payload' if (HERE/'payload').is_dir() else HERE
    sys.path.insert(0, str(source/'scripts/wave'))
    from build_lease import acquire
    targets = set()
    if args.action == 'uninstall':
        targets.update((current, previous))
    elif args.action == 'install' and previous != current:
        targets.add(previous)
    with ExitStack() as leases:
        try:
            for path in targets - {None}:
                leases.enter_context(acquire(path, exclusive=True))
        except BlockingIOError:
            sys.exit('CCC is still using this build. Retry after active work completes.')
        apply_locked(args, current, previous, owned)


def apply_locked(args, current, previous, owned):""")
    # The installed entry must see its marker during its own smoke test.
    start = b"    subprocess.run([sys.executable,'-E','-s','-B',dest/'scripts/ccc_preview.py','--help'],"
    marker = b"    (dest/'.ccc-owned').write_text('ccc-wave 0.0.16')\n"
    if marker + start not in manager:
        if manager.count(marker) != 1 or manager.count(start) != 1:
            raise ValueError('Unexpected build smoke test')
        manager = manager.replace(marker, b'').replace(start, marker + start)
    return manager


def protect_entry(script):
    return replace_once(script, "    raise SystemExit(main())", """    build = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(build/'scripts/wave'))
    from build_lease import acquire
    try:
        lease = acquire(build)
    except BlockingIOError:
        sys.exit('CCC is replacing this build. Retry from the current installation.')
    with lease:
        raise SystemExit(main())""")
