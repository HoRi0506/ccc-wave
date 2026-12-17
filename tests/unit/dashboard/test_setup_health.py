"""No remote calls, credential output or repeated repair attempts."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import setup_health
from connection_action import action


class HealthTests(unittest.TestCase):
    def test_action(self):
        self.assertEqual(action('connected',False,False),'needs_session')
        self.assertEqual(action('connected',True,True),'ready')
        for state in ('unknown','disconnected','offline'):
            self.assertEqual(action(state,True,False),'connect')
            self.assertEqual(action(state,True,True),'needs_attention')
        for state in ('denied','incompatible','invalid'):
            self.assertEqual(action(state,True,False),'needs_attention')

    def test_no_paid_calls_or_untrusted_status(self):
        status = dict(schema='ccc.subscription-status.v1',scope='authentication_status_only',
                      model_calls=0,codex=dict(subscription_reported=True, failure=None),
                      claude=dict(subscription_reported=False))
        with patch('setup_health.subprocess.run') as invoke:
            engine = Path('/trusted/engine')
            invoke.return_value.stdout = json.dumps(status)
            self.assertEqual(setup_health.subscriptions(engine),(True,False))
            self.assertEqual(invoke.call_args.args[0],[engine,'csetup','subscription-status'])
            self.assertEqual(invoke.call_args.kwargs['cwd'],'/')
            for bad in ('invalid','[]',json.dumps(dict(status,model_calls=1))):
                invoke.return_value.stdout = bad
                self.assertEqual(setup_health.subscriptions(engine),(False,False))
            invoke.side_effect = subprocess.CalledProcessError(1, 'probe')
            self.assertEqual(setup_health.subscriptions(engine),(False,False))

    def test_no_session_or_denied(self):
        from unittest.mock import Mock
        viewer = Mock(side_effect=PermissionError('private endpoint'))
        with patch.dict(sys.modules, dashboard=SimpleNamespace(shared_viewer=viewer)), \
                patch.dict(os.environ, clear=True):
            self.assertEqual(setup_health.connection(),'needs_session')
            viewer.assert_not_called()
            os.environ['CODEX_THREAD_ID'] = 'test'
            self.assertIn('access denied', setup_health.connection())
            viewer.assert_called_once_with(report_denied=True)

    def test_offline_recovers_once_and_confirms(self):
        from unittest.mock import Mock
        viewer = Mock(side_effect=[None,('private','/tmp/example')])
        with patch.dict(sys.modules, dashboard=SimpleNamespace(shared_viewer=viewer)), \
                patch.dict(os.environ, dict(CODEX_THREAD_ID='test'),clear=True), \
                patch('board_health.probe',return_value='0.0.16'), \
                patch('presence.register',return_value=True) as register, \
                patch('session_control.observe',return_value={'current':'unknown'}):
            self.assertEqual(setup_health.connection(),'unconfirmed')
            register.assert_called_once()
            self.assertEqual(viewer.call_count,2)
