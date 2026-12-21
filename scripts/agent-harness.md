# Coding-agent CLI harness

`verify_agent_harness.py` verifies that a fresh, plan-only coding-agent CLI
session returns a new nonce in its **final answer**, twice, without replaying
the first nonce or changing this Git checkout. It does not test CodeRabbit
reviews, configuration validity, coding quality, or model/provider identity.

From the repository root, with the selected CLIs installed and configured:

```bash
python3 -B scripts/verify_agent_harness.py \
  --agents codex claude command-code --timeout 60
```

`--repo /absolute/path/to/checkout` selects another Git checkout;
`--agents codex` tests one adapter. The default is this checkout and all three
agents. Timeout is in seconds **per invocation**. The script creates a new
system-temporary artifact directory outside the repository, writes
`report.json`, `stdout.log`, `stderr.log`, and (for Codex) `final-message.txt`,
and prints the JSON report. It exits `0` on pass, `1` on contract failure,
and `2` on setup failure. Temporary artifacts may be cleaned by the OS.

The script uses `codex exec --ephemeral --sandbox read-only`,
`claude --print --permission-mode plan --no-session-persistence`, and
`command-code --print --plan --no-session`. Input is passed via stdin, not a
shell command. It accepts only the final-message file, Claude's successful
JSON `result`, or Command Code's successful final NDJSON `finalText`; event
logs and echoed prompts cannot satisfy the nonce assertion. A checkout
snapshot includes the index, tracked and untracked file contents (including
ignored untracked files), HEAD and symbolic-ref state, all refs, and the local
Git config. Transient edits reverted between the two snapshots are outside the
snapshot contract; large ignored trees such as `node_modules` increase snapshot
time. CLI account settings determine any provider/model used; this report
records only the CLI.

Run the offline contract tests without invoking any agent account:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover \
  -s tests -p 'test_verify_agent_harness.py' -v
```
