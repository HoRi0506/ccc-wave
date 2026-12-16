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
