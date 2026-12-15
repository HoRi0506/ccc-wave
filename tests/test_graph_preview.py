import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'wave'))
from graph_preview import preview, graph


class GraphPreviewTests(unittest.TestCase):
    def test_reverse_fork_and_join(self):
        tasks = [dict(id='merge', depends_on=['a','b']), dict(id='a', depends_on=['base']),
                 dict(id='b', depends_on=['base']), dict(id='base')]
        result = preview(tasks)
        self.assertFalse(result['dispatchable'])
        self.assertEqual(result['model_calls'], 0)
        self.assertEqual(result['levels'], [['base'], ['a','b'], ['merge']])
        self.assertEqual(result['nodes'][0], dict(id='merge',receives=['a','b']))
        self.assertEqual(result['nodes'][-1]['receives'], [])

    def test_wide(self):
        tasks = [dict(id='task'+str(i)) for i in range(8)]
        self.assertEqual(len(preview(tasks)['nodes']), 8)
        with self.assertRaises(ValueError):
            graph(tasks+[dict(id='overflow')])

    def test_invalid(self):
        for tasks in ([], [dict(id='a')]*2, [dict(id='a',depends_on=['missing'])],
                      [dict(id='a',depends_on=['b']),dict(id='b',depends_on=['a'])],
                      [dict(id='a',files=['private'])], [None]):
            with self.subTest(tasks=tasks), self.assertRaises(ValueError):
                graph(tasks)
