"""Regression cases for portable setup verification."""
import unittest

from .doctor_contract import missing
from .session_contract import classify


class SetupContract(unittest.TestCase):
    def test_exact_labels(self):
        lines = ['preview script: OK', 'orchestrator: OK', 'dashboard: OK',
                 'python3: OK', 'codex: OK (npm)', 'claude: OK (standalone)']
        report = '\n'.join(lines)
        self.assertEqual(missing(report), [])
        self.assertEqual(missing(report + '\ncodex: MISSING'), ['codex'])
        self.assertEqual(missing(report.replace('OK (npm)', 'OKAY')), ['codex'])

    def test_no_false_registration(self):
        live = dict(current='connected', connected=1)
        self.assertEqual(classify(0, '', live), 'connected')
        self.assertEqual(classify(1, '', live), 'unavailable')
        self.assertEqual(classify(1, 'ccc-preview:dashboard-access-denied', live), 'denied')
        for session in (None, {}, dict(live, connected=True), dict(live, current='other')):
            self.assertEqual(classify(0, '', session), 'unconfirmed')
