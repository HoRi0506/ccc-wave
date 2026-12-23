"""Independent checks for native interrupted pair reuse (ccc_retry_plan tag 661)."""

import copy
import ctypes
import importlib
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
PAIR = 2
ORDINARY = 659
INTERRUPTED = 661
APPROVED = (0x21, 0x5431, 0x546)
PENDING = 0x7
DENIED = 0x6
REVISED = 0x31
UNREVIEWED = 0x1
SKIPPED_DIRS = {"tests", "target", "build", "dist", "node_modules", "__pycache__"}


def pack(lane1, lane2):
    return lane1 | (lane2 << 16)


def expected(first, words, files):
    """State the reuse rule directly, without sharing production code."""
    for lane in (1, 2):
        peer = 2 - lane
        if (
            first & lane
            and words[lane - 1] in APPROVED
            and words[peer] in (PENDING, DENIED)
            and files[peer] == 0
        ):
            return lane
    return 0


def source_dir(module):
    """Locate a flat source module; differing copies are an error, not a guess."""
    found = []
    for folder, names, files in os.walk(ROOT):
        names[:] = sorted(
            name
            for name in names
            if name not in SKIPPED_DIRS and not name.startswith(".")
        )
        if module + ".py" in files:
            found.append(Path(folder) / (module + ".py"))
    if not found:
        raise AssertionError(f"{module}.py not found under {ROOT}")
    if len({path.read_bytes() for path in found}) != 1:
        raise AssertionError(f"ambiguous {module}.py: {found}")
    return str(found[0].parent)


def load_source(module):
    """Import a source module, adding only the directories it really needs."""
    for _ in range(32):
        try:
            return importlib.import_module(module)
        except ModuleNotFoundError as error:
            folder = source_dir(error.name)
            if folder in sys.path:
                raise
            sys.path.insert(0, folder)
            importlib.invalidate_caches()
    raise AssertionError(f"could not resolve imports of {module}")


class InterruptedNativeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("rustc")
        if compiler is None:
            raise unittest.SkipTest("rustc is not installed")
        build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(build.cleanup)
        library = str(Path(build.name) / "libccc_interrupted_test.so")
        command = [compiler, "--edition=2024", "--crate-type", "cdylib"]
        command += ["src/lib.rs", "-o", library]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        if result.returncode:
            raise AssertionError("native build failed:\n" + result.stderr)
        cls.library = ctypes.CDLL(library)
        cls.fn = cls.library.ccc_retry_plan
        cls.fn.argtypes = [ctypes.c_int64] * 7
        cls.fn.restype = ctypes.c_int64

    def interrupted(self, first, words, files=(0, 0), reserved=0):
        return self.fn(
            PAIR, first, files[0], pack(*words), files[1], reserved, INTERRUPTED
        )

    def ordinary(self, first, words):
        return self.fn(PAIR, first, 0, pack(*words), 0, 0, ORDINARY)

    def test_every_group_and_file_mask_matches_predicate(self):
        histories = APPROVED + (PENDING, DENIED, UNREVIEWED)
        mismatches = []
        for words in itertools.product(histories, repeat=2):
            for first in range(1, 4):
                for files in itertools.product(range(16), repeat=2):
                    actual = self.interrupted(first, words, files)
                    wanted = expected(first, words, files)
                    if actual != wanted:
                        mismatches.append((words, first, files, actual, wanted))
        self.assertEqual(mismatches[:10], [], f"{len(mismatches)} mismatches")

    def test_reuse_in_both_directions(self):
        for approved in APPROVED:
            for peer in (PENDING, DENIED):
                with self.subTest(approved=approved, peer=peer):
                    self.assertEqual(self.interrupted(1, (approved, peer)), 1)
                    self.assertEqual(self.interrupted(2, (peer, approved)), 2)
                    self.assertEqual(self.interrupted(3, (approved, peer)), 1)
                    self.assertEqual(self.interrupted(3, (peer, approved)), 2)

    def test_approved_lane_outside_first_group_is_not_reused(self):
        for approved in APPROVED:
            for peer in (PENDING, DENIED):
                with self.subTest(approved=approved, peer=peer):
                    self.assertEqual(self.interrupted(2, (approved, peer)), 0)
                    self.assertEqual(self.interrupted(1, (peer, approved)), 0)

    def test_only_peer_files_block_reuse(self):
        left = (APPROVED[0], PENDING)
        right = (PENDING, APPROVED[0])
        for mask in range(1, 16):
            with self.subTest(mask=mask):
                self.assertEqual(self.interrupted(1, left, (mask, 0)), 1)
                self.assertEqual(self.interrupted(1, left, (0, mask)), 0)
                self.assertEqual(self.interrupted(2, right, (0, mask)), 2)
                self.assertEqual(self.interrupted(2, right, (mask, 0)), 0)

    def test_two_complete_approvals_are_not_reused(self):
        for words in itertools.product(APPROVED, repeat=2):
            for first in range(1, 4):
                with self.subTest(words=words, first=first):
                    self.assertEqual(self.interrupted(first, words), 0)

    def test_malformed_arguments_are_rejected(self):
        words = (APPROVED[0], PENDING)
        for first in (-1, 0, 4, 1 << 32 | 1):
            with self.subTest(first=first):
                self.assertEqual(self.interrupted(first, words), -1)
        for mask in (-1, 16, 255, 1 << 32, -(1 << 63)):
            with self.subTest(mask=mask):
                self.assertEqual(self.interrupted(1, words, (mask, 0)), -1)
                self.assertEqual(self.interrupted(1, words, (0, mask)), -1)
        for reserved in (-1, 1, 1 << 32):
            with self.subTest(reserved=reserved):
                actual = self.interrupted(1, words, reserved=reserved)
                self.assertEqual(actual, -1)
        for history in (-1, 1 << 32 | pack(*words)):
            with self.subTest(history=history):
                actual = self.fn(PAIR, 1, 0, history, 0, 0, INTERRUPTED)
                self.assertEqual(actual, -1)

    def test_ordinary_tag_keeps_its_rules(self):
        for approved in APPROVED:
            with self.subTest(approved=approved):
                self.assertEqual(self.ordinary(3, (approved, PENDING)), 0)
                self.assertEqual(self.ordinary(3, (PENDING, approved)), 0)
                self.assertEqual(self.ordinary(3, (approved, DENIED)), 513)
                self.assertEqual(self.ordinary(3, (DENIED, approved)), 258)
        history = pack(APPROVED[0], DENIED)
        for hi, b, c in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            with self.subTest(hi=hi, b=b, c=c):
                self.assertLess(self.fn(PAIR, 3, hi, history, b, c, ORDINARY), 0)

    def test_denied_rules_agree_with_ordinary_tag(self):
        """Tag 659 packs reusable | failed << 8; tag 661 returns only the lane."""
        for approved, denied in itertools.product(APPROVED, (DENIED, REVISED)):
            for words, packed, lane in (
                ((approved, denied), 513, 1),
                ((denied, approved), 258, 2),
            ):
                with self.subTest(words=words, tag=ORDINARY):
                    self.assertEqual(self.ordinary(3, words), packed)
                with self.subTest(words=words, tag=INTERRUPTED):
                    self.assertEqual(self.interrupted(3, words), lane)

    def test_native_and_legacy_host_paths_agree(self):
        pending_carry = load_source("pending_carry")
        digest = load_source("plan").digest
        old = {"execution_order": True}
        groups = [[1], [2]]
        frame = dict(
            revision=1,
            calls=3,
            pulse=dict(interruption=1, call_counts=[3] * 3),
            rows=[
                ["work", 1, 0, "verified", "opus", "medium"],
                ["work", 2, 0, "pending", "sol", "high"],
                ["review", 1, 0, "verified", "sol", "xhigh"],
            ],
        )
        native = lambda name, *args: self.fn(*args)
        legacy = lambda name, *args: None

        def decide(folder, implementation):
            with mock.patch.object(
                pending_carry, "_native_call", wraps=implementation
            ) as call:
                result = pending_carry.approved_before_dispatch(
                    folder, old, copy.deepcopy(frame), copy.deepcopy(groups)
                )
            return result, [item.args for item in call.call_args_list]

        history = pack(APPROVED[0], PENDING)
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            marker = folder / "interrupted.json"
            marker.write_text(
                json.dumps({"phase": "go", "head": digest(old)}), encoding="utf-8"
            )
            marker.chmod(0o600)
            for peer_files, wanted in ((0, 1), (1, None)):
                if peer_files:
                    work = folder / "work-2.json"
                    work.write_text("{}", encoding="utf-8")
                    work.chmod(0o600)
                with self.subTest(peer_files=peer_files):
                    actual, calls = decide(folder, native)
                    self.assertEqual(actual, wanted)
                    args = (PAIR, 1, 0, history, peer_files, 0, INTERRUPTED)
                    self.assertIn(("ccc_retry_plan", *args), calls)
                    fallback, _ = decide(folder, legacy)
                    self.assertEqual(fallback, wanted)


if __name__ == "__main__":
    unittest.main()
