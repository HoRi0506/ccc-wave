"""Offline validation and opt-in orchestration checks for installed baselines."""

from pathlib import Path
import sys
import unittest
from unittest import mock


INSTALLED = Path(__file__).resolve().parents[2] / "installed"
_previous_path = list(sys.path)
sys.path.insert(0, str(INSTALLED))
try:
    import metrics_baselines
    import prior_metrics
finally:
    sys.path[:] = _previous_path


class TestBaselineValidation(unittest.TestCase):
    def setUp(self):
        self.first, self.second = metrics_baselines.BASELINES

    def reject(self, records):
        with self.assertRaises(ValueError):
            metrics_baselines.validate_baselines(records)

    def test_exact_profiles_and_immutable_records(self):
        records = metrics_baselines.validate_baselines(list(metrics_baselines.BASELINES))
        self.assertIsInstance(records, tuple)
        self.assertEqual(records, metrics_baselines.BASELINES)
        self.assertEqual(len({record.commit for record in records}), 2)
        self.assertEqual(sorted(record.has_body for record in records), [False, True])
        for record in records:
            self.assertEqual(record.version, 1)
            self.assertIs(record.has_diagnostic, True)
            self.assertIs(record.has_boundary, True)
            self.assertIs(record.has_thread, False)
            with self.assertRaises(AttributeError):
                record.has_body = not record.has_body
        self.assertIsInstance(metrics_baselines.BASELINES, tuple)
        self.assertEqual(prior_metrics.COMMIT, self.first.commit)

    def test_order_is_not_a_capability(self):
        records = [self.second, self.first]
        self.assertEqual(metrics_baselines.validate_baselines(records), tuple(records))
        records.clear()
        self.assertEqual(len(metrics_baselines.BASELINES), 2)

    def test_empty_missing_and_extra_profiles(self):
        for records in (
            [], (), (self.first,), (self.second,),
            (self.first, self.second, self.first),
            (self.first, self.second._replace(has_body=False)),
            (self.first._replace(has_body=True), self.second),
        ):
            with self.subTest(records=records):
                self.reject(records)

    def test_bad_hashes(self):
        for commit in (
            "", "a" * 39, "a" * 41, "g" * 40,
            self.first.commit.upper(), self.first.commit + "\n", None, 1,
        ):
            with self.subTest(commit=commit):
                self.reject((self.first._replace(commit=commit), self.second))

    def test_duplicate_commits(self):
        self.reject((self.first, self.first))
        self.reject((self.first, self.second._replace(commit=self.first.commit)))

    def test_unknown_pin_and_swapped_profiles(self):
        self.reject((self.first._replace(commit="0" * 40), self.second))
        self.reject((
            self.first._replace(commit=self.second.commit),
            self.second._replace(commit=self.first.commit),
        ))

    def test_flags_require_exact_bools(self):
        fields = ("has_diagnostic", "has_boundary", "has_body", "has_thread")
        for index in (0, 1):
            for field in fields:
                for value in (0, 1, None, "false"):
                    with self.subTest(index=index, field=field, value=value):
                        records = list(metrics_baselines.BASELINES)
                        records[index] = records[index]._replace(**{field: value})
                        self.reject(records)

    def test_wrong_boolean_capabilities(self):
        for index in (0, 1):
            for field in ("has_diagnostic", "has_boundary", "has_thread"):
                with self.subTest(index=index, field=field):
                    records = list(metrics_baselines.BASELINES)
                    records[index] = records[index]._replace(
                        **{field: not getattr(records[index], field)}
                    )
                    self.reject(records)

    def test_version_requires_integer_one(self):
        for version in (0, 2, True, "1", None):
            with self.subTest(version=version):
                self.reject((self.first._replace(version=version), self.second))

    def test_invalid_containers_and_records(self):
        for records in (None, "pins", {self.first, self.second}, iter((self.first, self.second))):
            with self.subTest(records=records):
                self.reject(records)
        for record in (None, tuple(self.first), self.first._asdict()):
            with self.subTest(record=record):
                self.reject((record, self.second))


class TestBuildGating(unittest.TestCase):
    def test_default_is_offline(self):
        with mock.patch.dict(prior_metrics.os.environ, {}, clear=True):
            with mock.patch.object(prior_metrics, "_build") as build:
                with mock.patch.object(prior_metrics.subprocess, "run") as run:
                    self.assertIsNone(prior_metrics.build(Path("unused")))
                    self.assertEqual(prior_metrics.build_all(Path("unused")), ())
                run.assert_not_called()
            build.assert_not_called()

    def test_each_existing_opt_in_builds_both(self):
        root = Path("unused")
        paths = (root / "old-library", root / "new-library")
        for environment in ({"GITHUB_ACTIONS": "true"}, {"CCC_TEST_PRIOR": "1"}):
            with self.subTest(environment=environment):
                with mock.patch.dict(prior_metrics.os.environ, environment, clear=True):
                    with mock.patch.object(prior_metrics, "_build", side_effect=paths) as build:
                        with mock.patch.object(prior_metrics.subprocess, "run") as run:
                            actual = prior_metrics.build_all(root)
                        run.assert_not_called()
                    self.assertEqual(actual, tuple(zip(metrics_baselines.BASELINES, paths)))
                    self.assertEqual(build.call_args_list, [
                        mock.call(root, baseline) for baseline in metrics_baselines.BASELINES
                    ])

    def test_legacy_build_entry_point_still_selects_original_pin(self):
        root = Path("unused")
        with mock.patch.dict(prior_metrics.os.environ, {"CCC_TEST_PRIOR": "1"}, clear=True):
            with mock.patch.object(prior_metrics, "_build", return_value=root / "library") as build:
                self.assertEqual(prior_metrics.build(root), root / "library")
            build.assert_called_once_with(root, metrics_baselines.BASELINES[0])

    def test_validation_precedes_builds_and_subprocesses(self):
        first, second = metrics_baselines.BASELINES
        invalid = (
            (), (first,), (first, first),
            (first._replace(commit="bad"), second),
            (first._replace(has_body=0), second),
            (first, second._replace(has_body=False)),
            (first._replace(commit="0" * 40), second),
        )
        for environment in ({}, {"GITHUB_ACTIONS": "true"}, {"CCC_TEST_PRIOR": "1"}):
            with mock.patch.dict(prior_metrics.os.environ, environment, clear=True):
                with mock.patch.object(prior_metrics, "_build") as build:
                    with mock.patch.object(prior_metrics.subprocess, "run") as run:
                        for records in invalid:
                            for builder in (prior_metrics.build, prior_metrics.build_all):
                                with self.subTest(environment=environment, records=records,
                                                  builder=builder.__name__):
                                    with mock.patch.object(prior_metrics, "BASELINES", records):
                                        with self.assertRaises(ValueError):
                                            builder(Path("unused"))
                        run.assert_not_called()
                    build.assert_not_called()


if __name__ == "__main__":
    unittest.main()
