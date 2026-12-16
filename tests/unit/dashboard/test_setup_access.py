"""A denied datagram must not be treated as a registered session."""
import io
import os
from contextlib import redirect_stderr
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


class SetupAccess(unittest.TestCase):
    def test_denied_send(self):
        dashboard = Path(__file__).resolve().parents[3] / 'wave/dashboard'
        endpoint = '/tmp/private-test.sock'
        viewer = SimpleNamespace(shared_viewer=lambda **kw: ('private-url', endpoint))
        with patch.dict(sys.modules, {'dashboard': viewer}), \
                patch.object(sys, 'path', [str(dashboard), *sys.path]), \
                patch.dict(os.environ, {'CODEX_THREAD_ID': 'test-session'}, clear=True):
            import presence
            import setup_viewer
            with patch.object(presence.socket, 'socket') as socket, redirect_stderr(io.StringIO()) as err:
                send = socket.return_value.__enter__.return_value.sendto
                send.side_effect = PermissionError(endpoint)
                self.assertIsNone(setup_viewer.connect())
                self.assertIn('dashboard-access-denied', err.getvalue())
                self.assertNotIn('private', err.getvalue())
                self.assertFalse(presence.register(endpoint))
                self.assertEqual(send.call_count, 2)
