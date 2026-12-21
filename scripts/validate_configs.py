#!/usr/bin/env python3
"""Validate every published CodeRabbit configuration example."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]


class DuplicateKeyError(ValueError):
    """Raised when a YAML mapping declares the same key more than once."""


class UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys instead of keeping the last one."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        self.flatten_mapping(node)
        mapping: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                duplicate = key in mapping
            except TypeError as error:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found unhashable key ({error})",
                    key_node.start_mark,
                ) from error
            if duplicate:
                raise DuplicateKeyError(
                    f"duplicate YAML key {key!r} at line {key_node.start_mark.line + 1}"
                )
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def _schema_for_value(schema: dict[str, Any], value: Any) -> dict[str, Any]:
    options = schema.get("anyOf")
    if not isinstance(options, list):
        return schema
    for option in options:
        if isinstance(option, dict) and not list(Draft202012Validator(option).iter_errors(value)):
            return option
    return schema


def find_unknown_keys(value: Any, schema: dict[str, Any], path: str = "") -> list[str]:
    """Find keys accepted by YAML but absent from the configuration schema."""

    schema = _schema_for_value(schema, value)
    errors: list[str] = []
    if isinstance(value, dict):
        properties = schema.get("properties")
        if isinstance(properties, dict):
            additional = schema.get("additionalProperties")
            for key, child in value.items():
                child_path = f"{path}.{key}" if path else key
                if key not in properties:
                    if isinstance(additional, dict):
                        errors.extend(find_unknown_keys(child, additional, child_path))
                    else:
                        errors.append(child_path)
                    continue
                child_schema = properties[key]
                if isinstance(child_schema, dict):
                    errors.extend(find_unknown_keys(child, child_schema, child_path))
        elif isinstance(schema.get("additionalProperties"), dict):
            for key, child in value.items():
                child_path = f"{path}.{key}" if path else key
                errors.extend(find_unknown_keys(child, schema["additionalProperties"], child_path))
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, child in enumerate(value):
            errors.extend(find_unknown_keys(child, schema["items"], f"{path}[{index}]"))
    return errors


def find_duplicate_names(config: dict[str, Any]) -> list[str]:
    """Find duplicate names in custom checks and finishing-touch recipes."""

    reviews = config.get("reviews", {})
    if not isinstance(reviews, dict):
        return []
    pre_merge = reviews.get("pre_merge_checks", {})
    finishing = reviews.get("finishing_touches", {})
    locations = (
        (
            "reviews.pre_merge_checks.custom_checks",
            pre_merge.get("custom_checks", []) if isinstance(pre_merge, dict) else [],
        ),
        (
            "reviews.finishing_touches.custom",
            finishing.get("custom", []) if isinstance(finishing, dict) else [],
        ),
    )
    duplicates: list[str] = []
    for location, entries in locations:
        if not isinstance(entries, list):
            continue
        names = [entry["name"] for entry in entries if isinstance(entry, dict) and isinstance(entry.get("name"), str)]
        for name, count in Counter(names).items():
            if count > 1:
                duplicates.append(f"{location}: duplicate name {name!r}")
    return duplicates


def find_invalid_path_instructions(config: dict[str, Any]) -> list[str]:
    """Reject duplicate or ambiguous path instruction globs."""

    reviews = config.get("reviews", {})
    if not isinstance(reviews, dict):
        return []
    instructions = reviews.get("path_instructions", [])
    if not isinstance(instructions, list):
        return []

    errors: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(instructions):
        if not isinstance(entry, dict):
            continue
        pattern = entry.get("path")
        if not isinstance(pattern, str):
            continue
        location = f"reviews.path_instructions[{index}]"
        if pattern in seen:
            errors.append(f"{location}: duplicate path instruction: {pattern}")
        seen.add(pattern)
        if not pattern or "**." in pattern or "**/**" in pattern:
            errors.append(f"{location}: ambiguous path glob: {pattern}")
    return errors


def validate_config(path: Path, schema: dict[str, Any], root: Path) -> list[str]:
    errors: list[str] = []
    relative = path.relative_to(root)
    try:
        value = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueKeyLoader)
    except Exception as error:  # pragma: no cover - parser-specific diagnostics
        return [f"{relative}: YAML parse failed: {error}"]
    if not isinstance(value, dict):
        return [f"{relative}: top-level value must be a mapping"]

    validator = Draft202012Validator(schema)
    for error in validator.iter_errors(value):
        location = ".".join(str(item) for item in error.absolute_path) or "<root>"
        errors.append(f"{relative}:{location}: {error.message}")
    for key in find_unknown_keys(value, schema):
        errors.append(f"{relative}:{key}: unknown configuration key")
    errors.extend(f"{relative}: {error}" for error in find_duplicate_names(value))
    errors.extend(f"{relative}: {error}" for error in find_invalid_path_instructions(value))
    return errors


def validate_repository(root: Path = ROOT) -> list[str]:
    root = root.resolve()
    schema = json.loads((root / "schema.v2.json").read_text())
    Draft202012Validator.check_schema(schema)
    errors: list[str] = []
    for path in sorted((root / "configs").glob("**/*.yaml")):
        errors.extend(validate_config(path, schema, root))
    return errors


def main() -> int:
    errors = validate_repository()
    config_count = len(list((ROOT / "configs").glob("**/*.yaml")))
    if errors:
        print(f"Validated {config_count} configuration files with {len(errors)} error(s).")
        print("\n".join(errors))
        return 1
    print(f"Validated {config_count} configuration files: 0 errors.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
