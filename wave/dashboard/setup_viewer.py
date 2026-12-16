"""Respect restricted local environments and keep setup separate from delivery."""
import os
import sys


def connect():
    from dashboard import shared_viewer
    import presence

    managed = 'CCC_LIVE_SOCKET' not in os.environ and os.getenv('CCC_LIVE_DEMO') != '1'
    try:
        viewer = shared_viewer(resume=managed, report_denied=True)
        if viewer and managed:
            presence.register(viewer[1], report_denied=True)
        if not viewer:
            print('ccc-preview:existing-dashboard-unavailable', file=sys.stderr)
        return viewer
    except PermissionError:
        print('ccc-preview:dashboard-access-denied — local dashboard or socket access '
              'was denied. Check user permissions or sandbox restrictions. '
              'Open a terminal as the same user, run '
              '"$HOME/.local/ccc-wave/bin/ccc-wave" dashboard and retry $csetup '
              'in the original conversation. Session registration is not confirmed.',
              file=sys.stderr)
        return None
