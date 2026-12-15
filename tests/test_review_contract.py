"""Review and execution confirmation must interpret the same candidate index."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'wave'))
from peers import Peers


class ReviewContractTest(unittest.TestCase):
    def test_assigned_plan_and_confirmation_share_one_based_contract(self):
        peer = Mock(assignment={'draft': {}})
        peer.call.return_value = {'verdict': 'pass', 'findings': []}
        for stage in ('odyssey', 'confirm'):
            Peers.approve(peer, stage, {})
        rules = [item.args[3] for item in peer.call.call_args_list]
        self.assertEqual(rules[0], rules[1])
        self.assertIn('1-based selected', rules[0])
        Peers.approve(peer, 'review', {}, lane=1)
        self.assertNotIn('1-based selected', peer.call.call_args.args[3])
        peer.assignment = None
        Peers.approve(peer, 'odyssey', {})
        self.assertNotIn('1-based selected', peer.call.call_args.args[3])
