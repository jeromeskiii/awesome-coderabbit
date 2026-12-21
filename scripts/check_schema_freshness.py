#!/usr/bin/env python3
"""Compare the vendored CodeRabbit schema with the hosted schema."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_URL = "https://coderabbit.ai/integrations/schema.v2.json"
MAX_DIFFERENCES = 50


def fetch_schema(url: str, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        url, headers={"User-Agent": "awesome-coderabbit-schema-freshness"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        schema = json.loads(response.read().decode("utf-8"))
    if not isinstance(schema, dict):
        raise ValueError("upstream schema must be a JSON object")
    return schema


def compare_schemas(local: Any, upstream: Any, path: str = "$") -> list[str]:
    """Return human-readable paths where the vendored and hosted schemas differ."""
    if type(local) is not type(upstream):
        return [f"{path}: type {type(local).__name__} -> {type(upstream).__name__}"]
    if isinstance(local, dict) and isinstance(upstream, dict):
        differences: list[str] = []
        for key in sorted(set(local) | set(upstream)):
            child = f"{path}.{key}"
            if key not in local:
                differences.append(f"{child}: added upstream")
            elif key not in upstream:
                differences.append(f"{child}: only in vendored schema")
            else:
                differences.extend(compare_schemas(local[key], upstream[key], child))
        return differences
    if isinstance(local, list) and isinstance(upstream, list):
        differences = []
        for index in range(max(len(local), len(upstream))):
            child = f"{path}[{index}]"
            if index >= len(local):
                differences.append(f"{child}: added upstream")
            elif index >= len(upstream):
                differences.append(f"{child}: only in vendored schema")
            else:
                differences.extend(compare_schemas(local[index], upstream[index], child))
        return differences
    if local != upstream:
        return [f"{path}: value changed"]
    return []


def check(
    local_path: Path = ROOT / "schema.v2.json",
    url: str = UPSTREAM_URL,
    timeout: float = 20.0,
) -> dict[str, Any]:
    local = json.loads(local_path.read_text(encoding="utf-8"))
    upstream = fetch_schema(url, timeout)
    differences = compare_schemas(local, upstream)
    return {
        "status": "drift" if differences else "match",
        "local": str(local_path),
        "url": url,
        "difference_count": len(differences),
        "differences": differences[:MAX_DIFFERENCES],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, default=ROOT / "schema.v2.json")
    parser.add_argument("--url", default=UPSTREAM_URL)
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args(argv)
    try:
        report = check(args.local, args.url, args.timeout)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "match" else 1


if __name__ == "__main__":
    sys.exit(main())
