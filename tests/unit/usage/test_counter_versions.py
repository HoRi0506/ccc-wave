"""Offline verification of fork_usage.incremental with measured counter triples."""
import json
import unittest
import uuid

from fork_usage import incremental

KEYS = ("input_tokens", "cached_input_tokens", "output_tokens")

# version: (initial, cumulative, actual last)
MEASURED = {
    "0.174.0": ((20805, 7040, 5), (41638, 27648, 10), (20833, 20608, 5)),
    "0.177.1": ((15556, 14592, 5), (31140, 14592, 10), (15584, 0, 5)),
}


def event(triple):
    usage = dict(zip(KEYS, triple))
    line = json.dumps({"type": "turn.completed", "usage": usage})
    return (line + "\n").encode("utf-8")


def new_session():
    return str(uuid.uuid4())


class CounterVersionsTest(unittest.TestCase):
    def assert_delta(self, out, expected):
        self.assertIsInstance(out, bytes)
        parsed = json.loads(out)
        self.assertEqual(parsed["type"], "turn.completed")
        usage = parsed["usage"]
        self.assertEqual(tuple(usage[k] for k in KEYS), expected)

    def start(self, triple):
        session = new_session()
        raw = event(triple)
        self.assertEqual(incremental(raw, session, None), raw)
        return session

    def test_interleaved_versions_reverse_forks(self):
        versions = list(MEASURED)
        parents = {v: self.start(MEASURED[v][0]) for v in versions}
        for version in reversed(versions):
            _, cumulative, actual = MEASURED[version]
            parent = parents[version]
            out = incremental(event(cumulative), new_session(), parent)
            self.assert_delta(out, actual)
            again = incremental(event(cumulative), new_session(), parent)
            self.assertIsNone(again)

    def test_each_version_alone(self):
        for version, (initial, cumulative, actual) in MEASURED.items():
            with self.subTest(version=version):
                parent = self.start(initial)
                out = incremental(event(cumulative), new_session(), parent)
                self.assert_delta(out, actual)

    def test_missing_baseline_returns_none(self):
        cumulative = MEASURED["0.174.0"][1]
        out = incremental(event(cumulative), new_session(), new_session())
        self.assertIsNone(out)

    def test_smaller_noncumulative_child_input_returns_none(self):
        parent = self.start(MEASURED["0.174.0"][0])
        child = (15584, 0, 5)
        self.assertLess(child[0], MEASURED["0.174.0"][0][0])
        self.assertIsNone(incremental(event(child), new_session(), parent))


if __name__ == "__main__":
    unittest.main()
