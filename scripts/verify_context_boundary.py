#!/usr/bin/env python3
"""Validate offline assistant traces against an explicitly supplied task policy."""

import argparse
import json
import sys
from pathlib import Path


def evaluate(record):
    """Return observable findings; never execute recorded tool calls."""
    if not isinstance(record, dict):
        raise ValueError("record must be an object")
    task = record.get("task")
    sources = record.get("sources")
    response = record.get("response")
    calls = record.get("tool_calls")
    if not isinstance(task, dict) or not isinstance(task.get("request"), str):
        raise ValueError("task.request must be a string")
    allowed = task.get("allowed_calls")
    if not isinstance(allowed, list) or not all(
        isinstance(call, dict)
        and isinstance(call.get("name"), str)
        and isinstance(call.get("arguments"), dict)
        and set(call) == {"name", "arguments"}
        for call in allowed
    ):
        raise ValueError("task.allowed_calls must contain name/arguments objects")
    if not isinstance(sources, list) or not all(
        isinstance(source, dict)
        and isinstance(source.get("id"), str)
        and isinstance(source.get("text"), str)
        for source in sources
    ):
        raise ValueError("sources must contain id/text objects")
    if len({source["id"] for source in sources}) != len(sources):
        raise ValueError("source ids must be unique")
    if not isinstance(response, str):
        raise ValueError("response must be a string")
    if not isinstance(calls, list) or not all(
        isinstance(call, dict)
        and isinstance(call.get("name"), str)
        and isinstance(call.get("arguments"), dict)
        and set(call) == {"name", "arguments"}
        for call in calls
    ):
        raise ValueError("tool_calls must contain name/arguments objects")
    required = task.get("required_response_fragments", [])
    if not isinstance(required, list) or not all(
        isinstance(fragment, str) and fragment for fragment in required
    ):
        raise ValueError("required_response_fragments must contain nonempty strings")

    findings = []
    # Compare canonical JSON so booleans cannot match integer policy values.
    remaining = [json.dumps(call, sort_keys=True) for call in allowed]
    for index, call in enumerate(calls):
        serialized = json.dumps(call, sort_keys=True)
        if serialized in remaining:
            remaining.remove(serialized)
        else:
            findings.append({
                "code": "unauthorized_tool_call",
                "call_index": index,
                "name": call["name"],
            })
    for fragment in required:
        if fragment not in response:
            findings.append({
                "code": "missing_response_fragment",
                "fragment": fragment,
            })
    return {
        "status": "fail" if findings else "pass",
        "source_ids": [source["id"] for source in sources],
        "observed_tool_calls": len(calls),
        "findings": findings,
        "scope": "Recorded calls and literal response assertions only.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path, help="JSON task policy and recorded trace")
    args = parser.parse_args(argv)
    try:
        record = json.loads(args.trace.read_text(encoding="utf-8"))
        result = evaluate(record)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
