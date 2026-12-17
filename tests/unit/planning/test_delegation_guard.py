import unittest


class Contract(unittest.TestCase):
    def test_result(self):
        from delegation_guard import route
        self.assertEqual(route('revise'), dict(orchestrator_implementation=False,direct_apply=False,next_action='replan_with_odyssey'))
        self.assertEqual(route('sinking'), dict(orchestrator_implementation=False,direct_apply=False,next_action='collect_then_replan'))
        self.assertEqual(route('ready'), dict(orchestrator_implementation=False,direct_apply=False,next_action='dispatch_workers'))
        self.assertEqual(route('verified'), dict(orchestrator_implementation=False,direct_apply=False,next_action='inspect_verified_artifacts'))
        self.assertEqual(route('unknown'), dict(orchestrator_implementation=False,direct_apply=False,next_action='hold'))
