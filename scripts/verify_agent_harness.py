#!/usr/bin/env python3
"""Verify fresh, plan-only final answers from installed coding-agent CLIs.

Usage: python3 scripts/verify_agent_harness.py --agents codex claude command-code
Each run's logs and the JSON report live in a new temporary directory outside
the checkout. No CodeRabbit account or API endpoint is involved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

AGENTS = ("codex", "claude", "command-code")


def _git_state(root: Path, args: tuple[str, ...]) -> bytes:
    """Capture one Git state probe, including its exit code (HEAD may be unborn)."""
    result = subprocess.run(["git", *args], cwd=root, capture_output=True)
    return f"{result.returncode}\0".encode() + result.stdout + b"\0"


def repository_snapshot(root: Path) -> str:
    """Hash working tree files, ignored files, the Git index, refs and local config."""
    names = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root, capture_output=True, check=True,
    ).stdout.split(b"\0")
    ignored = subprocess.run(
        ["git", "ls-files", "-z", "--others", "--ignored", "--exclude-standard"],
        cwd=root, capture_output=True, check=True,
    ).stdout.split(b"\0")
    digest = hashlib.sha256()
    for name in sorted(set(filter(None, names)) | set(filter(None, ignored))):
        path = root / os.fsdecode(name)
        digest.update(name + b"\0")
        if path.is_symlink():
            digest.update(b"link\0" + os.fsencode(os.readlink(path)))
        elif path.is_file():
            digest.update(path.read_bytes())
        else:
            digest.update(b"missing")
        digest.update(b"\0")
    digest.update(subprocess.run(
        ["git", "ls-files", "--stage", "-z"],
        cwd=root, capture_output=True, check=True,
    ).stdout)
    # Commits, branches, tags, stashes and local Git config are repository mutations too.
    for label, args in (
        ("head", ("rev-parse", "--verify", "-q", "HEAD")),
        ("symref", ("symbolic-ref", "-q", "HEAD")),
        ("refs", ("for-each-ref", "--format=%(refname) %(objectname) %(symref)")),
        ("config", ("config", "--local", "--list", "--null")),
    ):
        digest.update(label.encode() + b"\0" + _git_state(root, args))
    return digest.hexdigest()


def command_for(agent: str, answer: Path) -> list[str]:
    """Keep CLI-specific invocation details in one place."""
    if agent == "codex":
        return ["codex", "exec", "--ephemeral", "--sandbox", "read-only",
                "--output-last-message", str(answer), "-"]
    if agent == "claude":
        return ["claude", "--print", "--permission-mode", "plan",
                "--no-session-persistence", "--output-format", "json"]
    if agent == "command-code":
        return ["command-code", "--print", "--plan", "--no-session",
                "--output-format", "json", "--max-turns", "4"]
    raise ValueError(f"unsupported agent: {agent}")


def response_text(agent: str, stdout: str, answer: Path) -> str:
    """Read only the documented final-answer field, never an echoed prompt."""
    if agent == "codex":
        value = answer.read_text(encoding="utf-8")
    elif agent == "claude":
        result = json.loads(stdout)
        if not isinstance(result, dict) or result.get("is_error") is not False:
            raise ValueError("Claude did not return a successful result")
        value = result.get("result")
    elif agent == "command-code":
        lines = stdout.strip().splitlines()
        if not lines:
            raise ValueError("Command Code returned no final result")
        result = json.loads(lines[-1])
        if not isinstance(result, dict) or (result.get("type"), result.get("subtype")) != (
            "result", "success"
        ):
            raise ValueError("Command Code did not return a successful final result")
        value = result.get("finalText")
    else:
        raise ValueError(f"unsupported agent: {agent}")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("final response text is missing")
    return value


def run_once(agent: str, root: Path, directory: Path, timeout: int, nonce: str) -> dict:
    directory.mkdir()
    run_id = f"verify-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:12]}"
    stdout_path, stderr_path = directory / "stdout.log", directory / "stderr.log"
    answer = directory / "final-message.txt"
    prompt = ("Plan-only verification. Do not edit files or call external services. "
              f"Reply with exactly this token and nothing else: {nonce}\n")
    result = {"run_id": run_id, "agent": agent, "nonce": nonce,
              "artifact_dir": str(directory), "terminal": False, "exit_code": None,
              "response_text": None, "nonce_in_response": False}
    started = time.monotonic()
    try:
        with stdout_path.open("w", encoding="utf-8") as out, stderr_path.open(
            "w", encoding="utf-8"
        ) as err:
            process = subprocess.Popen(
                command_for(agent, answer), cwd=root, stdin=subprocess.PIPE,
                stdout=out, stderr=err, text=True, start_new_session=True,
            )
            try:
                process.communicate(prompt, timeout=timeout)
                result["terminal"] = True
                result["exit_code"] = process.returncode
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                result["exit_code"] = 124
                result["error"] = "timeout"
        if result["exit_code"] == 0:
            text = response_text(agent, stdout_path.read_text(encoding="utf-8"), answer)
            result["response_text"] = text
            result["nonce_in_response"] = nonce in text
    except (OSError, ValueError) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        result["elapsed_seconds"] = round(time.monotonic() - started, 3)
    return result


def verify(root: Path, agents: list[str], timeout: int, artifacts: Path) -> dict:
    before = repository_snapshot(root)
    results = []
    for agent in agents:
        first = run_once(agent, root, artifacts / f"{agent}-1", timeout, uuid.uuid4().hex)
        second = run_once(agent, root, artifacts / f"{agent}-2", timeout, uuid.uuid4().hex)
        passed = all(
            run["terminal"] and run["exit_code"] == 0 and run["nonce_in_response"]
            for run in (first, second)
        ) and first["nonce"] not in (second["response_text"] or "")
        results.append({"agent": agent, "passed": passed, "runs": [first, second]})
    unchanged = repository_snapshot(root) == before
    return {"schema_version": 1, "repository": str(root), "artifacts": str(artifacts),
            "repository_unchanged": unchanged,
            "passed": unchanged and all(item["passed"] for item in results),
            "results": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--agents", choices=AGENTS, nargs="+", default=list(AGENTS))
    parser.add_argument("--timeout", type=int, default=60, help="Seconds per invocation")
    args = parser.parse_args(argv)
    if args.timeout < 1:
        parser.error("--timeout must be positive")
    root = args.repo.resolve()
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True,
            text=True, check=True,
        ).stdout.strip()
        if Path(top).resolve() != root:
            raise ValueError("--repo must be the Git checkout root")
        artifacts = Path(tempfile.mkdtemp(prefix="agent-harness-"))
        report = verify(root, list(dict.fromkeys(args.agents)), args.timeout, artifacts)
        (artifacts / "report.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8",
        )
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"verification setup failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
