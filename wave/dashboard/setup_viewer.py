"""Respect restricted local environments and keep setup separate from delivery."""
import http.client
import os
import re
import sys


def _with_managed_alias(viewer, presence):
    try:
        url, endpoint = viewer
        match = re.fullmatch(
            r'http://(?:127\.0\.0\.1|localhost):([0-9]{1,5})/?#[0-9a-f]{64}',
            url,
        )
        if not match:
            return viewer
        port = int(match.group(1))
        if not 1 <= port <= 65535:
            return viewer
        alias = presence.current_alias(endpoint)
        if not isinstance(alias, str) or not re.fullmatch(r'[0-9a-f]{16}', alias):
            return viewer
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
        try:
            connection.request('GET', '/')
            response = connection.getresponse()
            supported = (
                response.status == 200
                and response.getheader('X-CCC-Structure') == '1'
            )
        finally:
            connection.close()
        if supported:
            return (url + ':' + alias, endpoint)
    except Exception:
        return viewer
    return viewer


def connect():
    from dashboard import shared_viewer
    import presence

    managed = 'CCC_LIVE_SOCKET' not in os.environ and os.getenv('CCC_LIVE_DEMO') != '1'
    try:
        viewer = shared_viewer(resume=managed, report_denied=True)
        if viewer and managed:
            if presence.register(viewer[1], report_denied=True):
                viewer = _with_managed_alias(viewer, presence)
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
