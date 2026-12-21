"""Offline tests for the optional coding-agent CLI harness (no model traffic)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import verify_agent_harness as harness


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "checkout"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        (self.root / "tracked").write_text("original", encoding="utf-8")
        subprocess.run(["git", "add", "tracked"], cwd=self.root, check=True)
        self.artifacts = Path(self.temp.name) / "artifacts"
        self.artifacts.mkdir()

    def test_final_fields_only(self):
        answer = self.artifacts / "answer"
        answer.write_text("fresh", encoding="utf-8")
        self.assertEqual(harness.response_text("codex", "old", answer), "fresh")
        self.assertEqual(harness.response_text(
            "claude", json.dumps({"is_error": False, "result": "fresh"}), answer,
        ), "fresh")
        stream = "\n".join([
            json.dumps({"type": "event", "text": "old"}),
            json.dumps({"type": "result", "subtype": "success", "finalText": "fresh"}),
        ])
        self.assertEqual(harness.response_text("command-code", stream, answer), "fresh")
        for agent, output in [
            ("claude", json.dumps({"is_error": True, "result": "fresh"})),
            ("command-code", json.dumps({"type": "event", "text": "fresh"})),
            ("command-code", json.dumps({"type": "result", "subtype": "error",
                                         "finalText": "fresh"})),
        ]:
            with self.subTest(agent=agent, output=output):
                with self.assertRaises(ValueError):
                    harness.response_text(agent, output, answer)

    def test_fresh_two_run_contract_for_all_adapters(self):
        code = (
            "import json,sys,pathlib,re; "
            "token=re.search(r'[0-9a-f]{32}',sys.stdin.read()).group(); "
            "agent=sys.argv[1]; "
            "pathlib.Path(sys.argv[2]).write_text(token) if agent=='codex' else None; "
            "print(json.dumps({'is_error':False,'result':token}) if agent=='claude' else "
            "json.dumps({'type':'result','subtype':'success','finalText':token}) "
            "if agent=='command-code' else '')"
        )
        with patch.object(
            harness, "command_for",
            side_effect=lambda agent, answer: [
                sys.executable, "-c", code, agent, str(answer),
            ],
        ):
            report = harness.verify(self.root, list(harness.AGENTS), 5, self.artifacts)
        self.assertTrue(report["passed"])
        self.assertTrue(report["repository_unchanged"])
        for item in report["results"]:
            first, second = item["runs"]
            self.assertNotEqual(first["nonce"], second["nonce"])
            self.assertNotIn(first["nonce"], second["response_text"])
            self.assertTrue(item["passed"])

    def test_stale_answer_fails(self):
        with patch.object(
            harness, "command_for",
            side_effect=lambda agent, answer: [
                sys.executable, "-c",
                "import pathlib,sys;pathlib.Path(sys.argv[1]).write_text('old answer')",
                str(answer),
            ],
        ):
            report = harness.verify(self.root, ["codex"], 5, self.artifacts)
        self.assertFalse(report["passed"])
        self.assertEqual(report["results"][0]["runs"][0]["exit_code"], 0)
        self.assertEqual(report["results"][0]["runs"][0]["response_text"], "old answer")

    def test_previous_token_replayed_in_second_answer_fails(self):
        seen = []

        def fake_run(agent, root, directory, timeout, nonce):
            seen.append(nonce)
            return {"nonce": nonce, "terminal": True, "exit_code": 0,
                    "nonce_in_response": True,
                    "response_text": nonce if len(seen) == 1 else seen[0] + nonce}

        with patch.object(harness, "run_once", side_effect=fake_run):
            report = harness.verify(self.root, ["codex"], 5, self.artifacts)
        self.assertFalse(report["passed"])
        self.assertTrue(report["repository_unchanged"])

    def test_checkout_mutation_fails_even_with_valid_answers(self):
        def mutate(agent, root, directory, timeout, nonce):
            (root / "tracked").write_text("changed", encoding="utf-8")
            return {"nonce": nonce, "terminal": True, "exit_code": 0,
                    "nonce_in_response": True, "response_text": nonce}

        with patch.object(harness, "run_once", side_effect=mutate):
            report = harness.verify(self.root, ["codex"], 5, self.artifacts)
        self.assertTrue(report["results"][0]["passed"])
        self.assertFalse(report["repository_unchanged"])
        self.assertFalse(report["passed"])

    def test_snapshot_catches_untracked_and_index_changes(self):
        before = harness.repository_snapshot(self.root)
        extra = self.root / "untracked"
        extra.write_text("new", encoding="utf-8")
        self.assertNotEqual(harness.repository_snapshot(self.root), before)
        extra.unlink()
        (self.root / "tracked").write_text("staged", encoding="utf-8")
        subprocess.run(["git", "add", "tracked"], cwd=self.root, check=True)
        self.assertNotEqual(harness.repository_snapshot(self.root), before)

    def test_snapshot_catches_git_state_and_ignored_files(self):
        before = harness.repository_snapshot(self.root)
        subprocess.run(
            ["git", "-c", "user.email=test@example.invalid", "-c", "user.name=Test",
             "commit", "-q", "--allow-empty", "-m", "snapshot"],
            cwd=self.root, check=True,
        )
        after_commit = harness.repository_snapshot(self.root)
        self.assertNotEqual(after_commit, before)

        subprocess.run(["git", "branch", "feature"], cwd=self.root, check=True)
        after_branch = harness.repository_snapshot(self.root)
        self.assertNotEqual(after_branch, after_commit)

        (self.root / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
        after_ignore = harness.repository_snapshot(self.root)
        (self.root / "ignored.txt").write_text("one", encoding="utf-8")
        after_ignored = harness.repository_snapshot(self.root)
        self.assertNotEqual(after_ignored, after_ignore)
        (self.root / "ignored.txt").write_text("two", encoding="utf-8")
        after_edit = harness.repository_snapshot(self.root)
        self.assertNotEqual(after_edit, after_ignored)

        subprocess.run(
            ["git", "config", "--local", "snapshot.test", "1"], cwd=self.root, check=True,
        )
        self.assertNotEqual(harness.repository_snapshot(self.root), after_edit)

    def test_timeout_is_terminal_failure(self):
        with patch.object(
            harness, "command_for",
            return_value=[sys.executable, "-c", "import time;time.sleep(10)"],
        ):
            result = harness.run_once(
                "codex", self.root, self.artifacts / "attempt", 1, "a" * 32,
            )
        self.assertEqual(result["exit_code"], 124)
        self.assertFalse(result["terminal"])
        self.assertEqual(result["error"], "timeout")


if __name__ == "__main__":
    unittest.main()
