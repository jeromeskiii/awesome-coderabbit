import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.check_schema_freshness import compare_schemas


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_schema_freshness.py"


class SchemaFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def run_cli(self, local: Path, upstream: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--local", str(local),
             "--url", upstream.as_uri()],
            capture_output=True, text=True, check=False,
        )

    def test_identical_schemas_match(self):
        schema = {"properties": {"reviews": {"type": "object"}}}
        self.assertEqual(compare_schemas(schema, schema), [])

    def test_added_removed_and_changed_paths_are_reported(self):
        local = {"properties": {"a": {"type": "string"}, "b": 1}}
        upstream = {"properties": {"a": {"type": "number"}, "c": True}}
        self.assertEqual(
            compare_schemas(local, upstream),
            [
                "$.properties.a.type: value changed",
                "$.properties.b: only in vendored schema",
                "$.properties.c: added upstream",
            ],
        )

    def test_cli_reports_match_and_drift(self):
        schema = {"type": "object", "properties": {"language": {"type": "string"}}}
        local = self.root / "local.json"
        upstream = self.root / "upstream.json"
        local.write_text(json.dumps(schema), encoding="utf-8")
        upstream.write_text(json.dumps(schema), encoding="utf-8")
        match = self.run_cli(local, upstream)
        self.assertEqual(match.returncode, 0, match.stderr)
        self.assertEqual(json.loads(match.stdout)["status"], "match")

        upstream.write_text(json.dumps({"type": "object", "properties": {}}), encoding="utf-8")
        drift = self.run_cli(local, upstream)
        self.assertEqual(drift.returncode, 1, drift.stderr)
        report = json.loads(drift.stdout)
        self.assertEqual(report["status"], "drift")
        self.assertEqual(report["difference_count"], 1)
        self.assertEqual(report["differences"], ["$.properties.language: only in vendored schema"])

    def test_cli_reports_invalid_upstream_as_error(self):
        local = self.root / "local.json"
        local.write_text(json.dumps({"type": "object"}), encoding="utf-8")
        broken = self.root / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        result = self.run_cli(local, broken)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["status"], "error")


if __name__ == "__main__":
    unittest.main()
