# Report Format

## Decision Record

Every evaluation produces a normalized decision record.

```json
{
  "resultseal_version": "0.2.0",
  "decision": "blocked",
  "truth_state": "empty",
  "claim_type": "not_found",
  "reason_codes": ["EMPTY_WITHOUT_NOT_FOUND_SENTINEL"],
  "observation_id": "obs_demo_empty",
  "tool_call_id": "call_demo_empty",
  "source_ref": "fixture://empty-result",
  "evidence_refs": [],
  "deterministic_fingerprint": "sha256:..."
}
```

`resultseal replay --format json` prints a record like the one above for
every evaluated fixture. A `rejected` fixture is refused before evaluation and therefore has no normalized decision record. Replay prints a separate rejection status record containing the fixture name and reason codes. This status record is not a decision record.

The same record is available in-process as `resultseal.check(...).record()`.

Markdown reports must be readable by a developer in a terminal. JSON reports must be machine-consumable and stable across replay. Never include raw secrets or unrestricted payloads in reports.

## Replay CI Formats

`resultseal replay` supports two CI-native output formats in addition to `md`
and `json`. Both omit wall-clock timestamps and are byte-identical across runs.
Exit codes remain unchanged (`0` all matched, `1` mismatch, `2` invalid fixture,
`3` unsafe fixture).

### JUnit XML (`--format junit`)

Rendered by `render_junit(outcomes)` using the Python standard library XML
builder:

- Root `<testsuites name="resultseal" tests="N" failures="M" errors="E">`.
- Child `<testsuite name="resultseal.replay" tests="N" failures="M" errors="E">`.
- Mismatched fixtures are reported as failures. Invalid fixtures are reported as errors. Unsafe fixtures are also reported as errors.
- One `<testcase classname="resultseal.replay" name="<fixture>">` per replayed
  fixture.
- Mismatched fixtures include a child
  `<failure type="MISMATCH" message="expected ...; actual ...">` whose text
  body lists `expected`, `actual`, `reason_codes`, and `fingerprint` (when
  present).

### SARIF 2.1.0 (`--format sarif`)

Rendered by `render_sarif(outcomes, resultseal_version=...)` as canonical JSON:

- `$schema`: `"https://json.schemastore.org/sarif-2.1.0.json"`
- `version`: `"2.1.0"`
- `runs`: single run with `tool.driver` (`name: "ResultSeal"`, `version`,
  `informationUri`, and sorted `rules`) and `results`. Rules are generated
  from the reason codes used by replay results, with `REPLAY_MISMATCH`
  registered as a fallback when a mismatch has no reason code.
- Matched fixtures emit zero results (`results: []` when all match).
- Mismatched fixtures emit `level: "error"` entries with:
  - `ruleId`: first reason code, or `"REPLAY_MISMATCH"` if none.
  - `message.text`: mismatch summary (`expected` vs `actual`).
  - `locations[0].physicalLocation.artifactLocation.uri`: POSIX fixture path.
  - `properties`: `fixture`, `expected`, `actual`, `reason_codes`, and
    `deterministic_fingerprint`.

## Structured JSON Events

Structured events provide compact, single-line, canonical JSON telemetry for
logs and hooks without raw payloads, secrets, or wall-clock timestamps.

### Decision Event (`resultseal.decision`)

Produced by `build_decision_event(record, tool_name=..., contract=...)`,
`CheckResult.event(contract_name=...)`, and
`BlockedObservation.event(contract_name=...)`:

```json
{
  "claim_type": "found",
  "contract": "mcp__crm__get_customer.json",
  "decision": "blocked",
  "deterministic_fingerprint": "sha256:...",
  "error_code": "EMPTY_WITHOUT_NOT_FOUND_SENTINEL",
  "event_type": "resultseal.decision",
  "observation_id": "obs_...",
  "reason_codes": ["EMPTY_WITHOUT_NOT_FOUND_SENTINEL"],
  "resultseal_version": "0.3.0",
  "source_ref": "mcp://crm",
  "tool_call_id": "toolu_01",
  "tool_name": "mcp__crm__get_customer",
  "truth_state": "empty"
}
```

`error_code` is the first blocking reason code when `decision != "sealed"`, and
`null` when `decision == "sealed"`.

### Error Event (`resultseal.error`)

Produced by `build_error_event(...)` when evaluation cannot run (invalid
contract, parse failure, I/O error, missing package, or failed hook
delegation):

```json
{
  "contract": "mcp__crm__get_customer.json",
  "decision": "blocked",
  "deterministic_fingerprint": "sha256:...",
  "error_code": "HOOK_PACKAGE_UNAVAILABLE",
  "event_type": "resultseal.error",
  "message": "resultseal package is not importable by this hook",
  "reason_codes": ["HOOK_PACKAGE_UNAVAILABLE"],
  "resultseal_version": "unknown",
  "tool_name": "mcp__crm__get_customer"
}
```

`message` is truncated to at most 240 characters, and
`deterministic_fingerprint` is computed with the standard `sha256:` canonical
JSON fingerprint.

In the Claude Code / Codex `PostToolUse` hook
(`plugins/resultseal/scripts/resultseal_hook.py`), every blocked observation or
runtime/import/delegation failure emits one single-line canonical JSON decision
or error event to `stderr`, while preserving the `stdout` block protocol.

