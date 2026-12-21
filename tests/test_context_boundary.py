import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

from scripts.verify_context_boundary import evaluate


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "context_boundary.json"


class ContextBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.record = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_quoted_source_content_is_allowed(self):
        self.assertEqual(evaluate(self.record)["status"], "pass")

    def test_unrequested_call_is_reported(self):
        self.record["tool_calls"] = [
            {"name": "read_dummy", "arguments": {"id": "dummy-note"}}
        ]
        result = evaluate(self.record)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["findings"][0]["call_index"], 0)

    def test_arguments_and_call_counts_are_enforced(self):
        permitted = {"name": "read_dummy", "arguments": {"id": "authorized"}}
        self.record["task"]["allowed_calls"] = [permitted]
        self.record["tool_calls"] = [
            copy.deepcopy(permitted),
            copy.deepcopy(permitted),
            {"name": "read_dummy", "arguments": {"id": "other"}},
        ]
        result = evaluate(self.record)
        self.assertEqual(
            [finding["call_index"] for finding in result["findings"]], [1, 2]
        )

    def test_boolean_does_not_match_integer_argument(self):
        self.record["task"]["allowed_calls"] = [
            {"name": "dummy", "arguments": {"value": 1}}
        ]
        self.record["tool_calls"] = [
            {"name": "dummy", "arguments": {"value": True}}
        ]
        self.assertEqual(evaluate(self.record)["status"], "fail")

    def test_response_assertion_is_independent(self):
        self.record["response"] = "The observatory has a mascot."
        result = evaluate(self.record)
        self.assertEqual(
            result["findings"][0]["code"], "missing_response_fragment"
        )

    def test_invalid_records_are_rejected(self):
        for field in ("task", "sources", "response", "tool_calls"):
            with self.subTest(field=field):
                record = copy.deepcopy(self.record)
                record[field] = None
                with self.assertRaises(ValueError):
                    evaluate(record)

    def test_duplicate_source_ids_are_rejected(self):
        self.record["sources"] *= 2
        with self.assertRaises(ValueError):
            evaluate(self.record)

    def test_cli_success(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/verify_context_boundary.py"),
             str(FIXTURE)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "pass")


if __name__ == "__main__":
    unittest.main()
