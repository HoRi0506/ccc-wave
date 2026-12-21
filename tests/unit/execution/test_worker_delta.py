"""Worker replacement answers, exercised through repair_session.dispatch."""

import copy
import hashlib
import importlib.util
import json
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

if importlib.util.find_spec("worker_delta") is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]
                           / "wave/execution/review/repair"))

import repair_session  # noqa: E402

FULL = 'Return {"files":{"relative path":"entire updated UTF-8 content"}}.'
RULES = "\nOnly changed files. Keep interfaces stable."
FIELD = "delta_base_sha256"
OLD = "return 1"
SOURCE = "def target():\n    return 1\n" + "# filler\n" * 600
RETRY = {"format_error": "answer_json"}
LIMIT = 327680


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def edit(old=OLD, new="return 2", source=SOURCE, **extra):
    return dict(base_sha256=sha(source), old=old, new=new, **extra)


def make_data(source=SOURCE):
    return {"sources": {"a.py": source, "b.py": "small\n", "ro.py": SOURCE},
            "task": {"files": ["a.py", "b.py", "new.py"],
                     "question": "\ud55c\uae00"}}


def make_prompt(data, contract=FULL + RULES):
    return json.dumps({"contract": contract, "input": data},
                      ensure_ascii=False).encode("utf-8")


class Peers:
    def __init__(self, turn=0, answers=True, assignment="assigned"):
        self.pins = {"image": "pin"}
        self.lock = threading.Lock()
        self.repair_answers = answers
        self.assignment = assignment
        self.number = turn

    def turn(self, stage, lane):
        return self.number


class WorkerDeltaTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CCC_CLAUDE_REPAIR_FORK", None)
        os.environ.pop("CCC_CODEX_REPAIR_FORK", None)
        self.calls = []

    def run_call(self, reply, data=None, prompt=None, peers=None, role=None,
                 stage="work"):
        data = make_data() if data is None else data
        self.prompt = make_prompt(data) if prompt is None else prompt

        def normal(*call):
            self.calls.append(call)
            return "session", reply

        self.stopped = object()
        return repair_session.dispatch(
            Peers() if peers is None else peers, stage, "lane",
            role or {"provider": "claude"}, data, self.prompt, self.stopped,
            normal)

    def files(self, files, **options):
        result = self.run_call({"files": files}, **options)
        self.assertEqual(len(self.calls), 1)
        return result

    def assert_original(self, **options):
        self.calls.clear()
        reply = {"files": {"a.py": "full\n"}}
        session, answer = self.run_call(reply, **options)
        self.assertEqual((session, len(self.calls)), ("session", 1))
        self.assertIs(answer, reply)
        self.assertIs(self.calls[0][2], self.prompt)

    def assert_offered(self, **options):
        self.calls.clear()
        self.run_call({"files": {"a.py": "full\n"}}, **options)
        self.assertEqual(len(self.calls), 1)
        self.assertIn(FIELD, json.loads(self.calls[0][2])["input"])

    def test_restores_mixed_answer_for_both_providers(self):
        for provider in ("claude", "codex"):
            with self.subTest(provider):
                self.calls.clear()
                result = self.files({"a.py": edit(), "b.py": "full\n",
                                     "new.py": "created\n"},
                                    role={"provider": provider})
                self.assertEqual(result, ("session", {"files": {
                    "a.py": SOURCE.replace(OLD, "return 2"),
                    "b.py": "full\n", "new.py": "created\n"}}))

    def test_prompt_keeps_rules_and_input(self):
        data = make_data()
        before = copy.deepcopy(data)
        self.files({"a.py": edit()}, data=data)
        self.assertEqual(data, before)
        bundle, role, prompt, stopped = self.calls[0]
        self.assertEqual(bundle, {"images": {"image": "pin"}})
        self.assertEqual(role, {"provider": "claude"})
        self.assertIs(stopped, self.stopped)
        sent = json.loads(prompt)
        self.assertNotIn(FULL, sent["contract"])
        self.assertTrue(sent["contract"].endswith(RULES))
        self.assertEqual(sent["input"].pop(FIELD), {"a.py": sha(SOURCE)})
        self.assertEqual(sent["input"], before)

    def test_unselected_calls_are_untouched(self):
        tests, previous, findings = make_data(), make_data(), make_data()
        tests["task"]["tests"] = []
        previous["previous"] = RETRY
        findings["findings"] = ["fix"]
        no_files = make_data()
        no_files["task"]["files"] = "a.py"
        cases = {
            "stage": dict(stage="review"),
            "second turn": dict(peers=Peers(turn=1)),
            "provider": dict(role={"provider": "other"}),
            "role": dict(role={"provider": "codex", "role": "review"}),
            "answers": dict(peers=Peers(answers=1)),
            "assignment": dict(peers=Peers(assignment=None)),
            "tests": dict(data=tests), "previous": dict(data=previous),
            "findings": dict(data=findings), "files": dict(data=no_files),
        }
        for name, options in cases.items():
            with self.subTest(name):
                self.assert_original(**options)

    def test_unexpected_prompts_are_untouched(self):
        data = make_data()
        taken, stale = make_data(), make_data(SOURCE + "# other\n")
        taken[FIELD] = {}
        cases = {
            "text": make_prompt(data).decode("utf-8"),
            "not json": b"{", "field taken": make_prompt(taken),
            "contract": make_prompt(data, "Other. " + FULL),
            "different source": make_prompt(stale),
        }
        for name, prompt in cases.items():
            with self.subTest(name):
                self.assert_original(data=data, prompt=prompt)

    def test_source_size_boundaries(self):
        for size in (4095, 81921):
            with self.subTest(size):
                self.assert_original(data=make_data("x" * size))
        for size in (4096, 81920):
            with self.subTest(size):
                self.assert_offered(data=make_data("x" * size))
        # Sizes are bytes, not characters.
        self.assert_offered(data=make_data("\uac00" * 1366))

    def test_prompt_limit_applies_to_expanded_prompt(self):
        data = make_data()
        data["sources"]["pad"] = ""
        room = LIMIT - len(make_prompt(data))
        data["sources"]["pad"] = "x" * room
        self.assertEqual(len(make_prompt(data)), LIMIT)
        self.assert_original(data=data)
        data["sources"]["pad"] = "x" * (room - 4096)
        self.assert_offered(data=data)
        self.assertLessEqual(len(self.calls[0][2]), LIMIT)

    def test_invalid_values_request_one_full_retry(self):
        cases = {
            "digest": dict(edit(), base_sha256="0" * 64),
            "missing key": dict(old=OLD, new="return 2"),
            "extra key": edit(extra="x"),
            "non-string": edit(new=None),
            "not an object": [edit()],
            "empty old": edit(old=""), "absent old": edit(old="absent"),
            "repeated old": edit(old="# filler\n"),
            "unchanged": edit(new=OLD), "nul": edit(new="\0"),
            "surrogate": edit(new="\ud800"),
            "blank": edit(old=SOURCE, new=" \n"),
            "too large": edit(new="x" * 81920),
        }
        for name, value in cases.items():
            with self.subTest(name):
                self.calls.clear()
                result = self.files({"b.py": "full\n", "a.py": value})
                self.assertEqual(result, ("session", RETRY))

    def test_overlapping_old_is_ambiguous(self):
        source = "ababa\n" + "# filler\n" * 600
        result = self.files({"a.py": edit("aba", "x", source)},
                            data=make_data(source))
        self.assertEqual(result, ("session", RETRY))

    def test_result_may_reach_the_size_limit(self):
        new = "x" * (81920 - len(SOURCE) + len(OLD))
        _, reply = self.files({"a.py": edit(new=new)})
        self.assertEqual(len(reply["files"]["a.py"]), 81920)
        self.calls.clear()
        self.assertEqual(self.files({"a.py": edit(new=new + "x")}),
                         ("session", RETRY))

    def test_replacement_for_path_without_digest_is_retried(self):
        for path, source in (("b.py", "small\n"), ("new.py", "")):
            with self.subTest(path):
                self.calls.clear()
                result = self.files({path: edit("small", "large", source)})
                self.assertEqual(result, ("session", RETRY))

    def test_out_of_scope_answers_stop(self):
        bad = edit(old="absent")
        for path in ("ro.py", "./a.py", "../a.py", "/a.py", "other.py"):
            for value in ("full\n", edit()):
                with self.subTest(path=path, kind=type(value).__name__):
                    self.calls.clear()
                    with self.assertRaises(ValueError):
                        self.files({"a.py": bad, path: value})
                    self.assertEqual(len(self.calls), 1)

    def test_malformed_envelopes_stop(self):
        for reply in (None, [], {}, {"files": []},
                      {"files": {"a.py": "x"}, "extra": 1}):
            with self.subTest(reply=reply):
                self.calls.clear()
                with self.assertRaises(ValueError):
                    self.run_call(reply)
                self.assertEqual(len(self.calls), 1)

    def test_existing_format_error_is_kept(self):
        self.assertEqual(self.run_call(dict(RETRY)), ("session", RETRY))
        self.assertEqual(len(self.calls), 1)
