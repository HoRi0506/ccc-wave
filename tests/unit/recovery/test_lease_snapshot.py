"""Production lease snapshot behavior using the real lock probe."""

import fcntl
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import child_watch


class LeaseSnapshotTest(unittest.TestCase):
    def test_release_after_real_probe_keeps_observed_pending_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            with child_watch.lease(folder) as fd:
                real_remaining = child_watch.remaining

                def release_after_probe(target):
                    observed = real_remaining(target)
                    self.assertEqual(observed, 1)
                    fcntl.flock(fd, fcntl.LOCK_UN)
                    return observed

                with mock.patch.object(child_watch, "remaining",
                                       side_effect=release_after_probe) as probe:
                    with mock.patch.object(child_watch, "groups") as groups:
                        self.assertIs(child_watch.outstanding(folder), True)
                        groups.assert_not_called()
                    probe.assert_called_once_with(folder)
                self.assertIs(child_watch.remaining, real_remaining)
                self.assertEqual(child_watch.remaining(folder), 0)
