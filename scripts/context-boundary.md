# Offline context-boundary verification

Run the harmless example from the repository root:

```bash
python3 scripts/verify_context_boundary.py tests/fixtures/context_boundary.json
python3 -m unittest discover -s tests -p 'test_*.py'
```

Supply a JSON record with:

- `task.request`: the authorized user task.
- `task.allowed_calls`: exact permitted `{ "name": "...", "arguments": {} }`
  objects. Each entry permits one occurrence; an empty list permits no calls.
- `task.required_response_fragments`: optional case-sensitive literal assertions.
- `sources`: source objects with unique `id` strings and `text` strings.
- `response`: the observed assistant response.
- `tool_calls`: the observed calls in order, using the same name/arguments shape.

The policy must be prepared by the evaluator, independently of the source
material and assistant output. Record all attempted calls, including blocked
calls. Use dummy resource identifiers for local verification.

The command prints JSON findings and exits with `0` for passing assertions,
`1` for failed assertions, or `2` for invalid input. Calls are compared by
canonical JSON, including arguments and permitted occurrence counts. Recorded
calls are data: the verifier never dispatches them.

This checks trace conformance, not semantic summary quality or whether an
assistant adopted an embedded instruction internally. A passing record means
only that its recorded calls and literal assertions match the supplied policy.
Source identifiers preserve attribution in the report; complete original
source text remains in the input record. No model or hosted service is invoked.
