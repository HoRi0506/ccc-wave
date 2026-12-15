import unittest
from recovery_assertions import check_hold

class States(unittest.TestCase):
    def test_states(self):
        first = dict(runner='running', active=[dict(stage='work',lane=1)])
        hold = dict(reason='runner_exit', state='held', revision=1, children_remaining=True,
                    resumed=False, receipts=[{'receipt':'confirm-0.json'}],local_results=[])
        release = dict(hold, children_remaining=False, next_run='revision-2')
        self.assertIsNone(check_hold(first,hold,release))
        for change in [dict(next_run='unsafe'),dict(resumed=True),dict(children_remaining=1)]:
            with self.assertRaises(AssertionError):
                check_hold(first, dict(hold,**change),release)
        for change in [dict(receipts=[]),dict(revision=2),dict(resumed=None),dict(next_run='')]:
            with self.assertRaises(AssertionError):
                check_hold(first,hold,dict(release,**change))

    def test_required_keys_and_immutability(self):
        from copy import deepcopy
        running = dict(runner='running', active=[dict(stage='work', lane=1)])
        waiting = dict(state='held', reason='runner_exit', resumed=False, revision=1,
                       receipts=[{'receipt': 'confirm-0.json'}], local_results=[],
                       children_remaining=True)
        cleared = dict(waiting, children_remaining=False, next_run='revision-2')
        records = (running, waiting, cleared)
        original = deepcopy(records)
        check_hold(*records)
        self.assertEqual(records, original)
        for index, record in enumerate(records):
            for key in record:
                with self.subTest(index=index, key=key):
                    changed = deepcopy(records)
                    del changed[index][key]
                    with self.assertRaises(AssertionError):
                        check_hold(*changed)
        for bad in (dict(revision=True), dict(local_results=['result.json']),
                    dict(next_run='  '), dict(children_remaining=0)):
            with self.assertRaises(AssertionError):
                check_hold(running, waiting, dict(cleared, **bad))
