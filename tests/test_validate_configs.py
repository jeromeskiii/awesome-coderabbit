import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("validate_configs", ROOT / "scripts/validate_configs.py")
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Could not load config validator")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ConfigValidationTests(unittest.TestCase):
    def test_published_configs_are_valid(self):
        self.assertEqual(MODULE.validate_repository(ROOT), [])

    def test_unknown_nested_keys_are_rejected(self):
        schema = json.loads((ROOT / "schema.v2.json").read_text())
        errors = MODULE.find_unknown_keys({"reviews": {"not_a_setting": True}}, schema)
        self.assertEqual(errors, ["reviews.not_a_setting"])

    def test_duplicate_custom_names_are_rejected(self):
        config = {
            "reviews": {
                "pre_merge_checks": {
                    "custom_checks": [{"name": "same"}, {"name": "same"}],
                },
            },
        }
        self.assertEqual(
            MODULE.find_duplicate_names(config),
            ["reviews.pre_merge_checks.custom_checks: duplicate name 'same'"],
        )

    def test_duplicate_and_ambiguous_path_instructions_are_rejected(self):
        config = {
            "reviews": {
                "path_instructions": [
                    {"path": "backend/**/*.js"},
                    {"path": "backend/**/*.js"},
                    {"path": "**.ts"},
                ],
            },
        }
        self.assertEqual(
            MODULE.find_invalid_path_instructions(config),
            [
                "reviews.path_instructions[1]: duplicate path instruction: backend/**/*.js",
                "reviews.path_instructions[2]: ambiguous path glob: **.ts",
            ],
        )

    def test_malformed_custom_names_are_left_to_schema_validation(self):
        for section, key in (("pre_merge_checks", "custom_checks"), ("finishing_touches", "custom")):
            for entries in (None, 1, {}, [{"name": []}], [{"name": {"invalid": True}}]):
                with self.subTest(section=section, entries=entries):
                    config = {"reviews": {section: {key: entries}}}
                    self.assertEqual(MODULE.find_duplicate_names(config), [])

    def test_duplicate_yaml_keys_are_rejected(self):
        schema = json.loads((ROOT / "schema.v2.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "configs" / "dup.yaml"
            config.parent.mkdir()
            config.write_text("language: en-US\nlanguage: de-DE\n", encoding="utf-8")
            errors = MODULE.validate_config(config, schema, root)
        self.assertEqual(len(errors), 1)
        self.assertIn("dup.yaml", errors[0])
        self.assertIn("duplicate YAML key 'language'", errors[0])

    def test_published_configs_avoid_deprecated_settings(self):
        deprecated = []
        for path in sorted((ROOT / "configs").glob("**/*.yaml")):
            relative = path.relative_to(ROOT)
            config = MODULE.yaml.load(
                path.read_text(encoding="utf-8"), Loader=MODULE.UniqueKeyLoader
            )
            if not isinstance(config, dict):
                continue
            reviews = config.get("reviews")
            if isinstance(reviews, dict):
                if "request_changes_workflow" in reviews:
                    deprecated.append(f"{relative}: reviews.request_changes_workflow")
                if "allow_author_approval" in reviews:
                    deprecated.append(f"{relative}: reviews.allow_author_approval")
                for section in ("finishing_touches", "pre_merge_checks"):
                    value = reviews.get(section)
                    if isinstance(value, dict) and "docstrings" in value:
                        deprecated.append(f"{relative}: reviews.{section}.docstrings")
            code_generation = config.get("code_generation")
            if isinstance(code_generation, dict) and "docstrings" in code_generation:
                deprecated.append(f"{relative}: code_generation.docstrings")
        self.assertEqual(deprecated, [])

    def test_yaml_merge_keys_are_still_supported(self):
        loaded = MODULE.yaml.load(
            "defaults: &defaults\n  enabled: true\nreviews:\n  <<: *defaults\n",
            Loader=MODULE.UniqueKeyLoader,
        )
        self.assertEqual(loaded["reviews"], {"enabled": True})


if __name__ == "__main__":
    unittest.main()
