# Report Format

## Decision Record

Every evaluation produces a normalized decision record.

```json
{
  "resultseal_version": "0.6.1",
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
every evaluated fixture. The same record is available in-process as
`resultseal.check(...).record()`. The fingerprint covers the canonical JSON
of the displayed record, excluding the fingerprint itself. It identifies
the decision record. The payload and the full contract are outside its scope.

A fixture expecting rejection has no evaluated record or fingerprint.
A rejection produces `{"decision":"rejected","fixture":"<name>","reason_codes":["<CODE>"]}`.
Unexpectedly successful preparation produces
`{"decision":null,"fixture":"<name>","reason_codes":[]}` and counts as a mismatch.

## Redaction

Use `--redact source_ref --redact evidence_refs` to replace named top-level
record fields with `[REDACTED]` before fingerprinting. `check --format md`
also honors `--redact tool_name` and `--redact target_ref` in the input summary.
The report includes the reference clock. Pin `--now` for repeatable output.

Keep sensitive values out of names, paths, metadata and diagnostics. Redaction
does not scrub arbitrary message text, CI fixture labels or artifact paths.

## Replay CI Formats

`resultseal replay` supports two CI-native output formats in addition to `md`
and `json`. Both omit wall-clock timestamps and are reproducible for the same
fixtures, paths, version and clock. Replay exits 0 for a match and 1 for a
mismatch. An invalid or unsafe fixture document stops the run with exit 2
or 3 and a diagnostic on stderr. Neither CI format emits a partial report.

### JUnit XML (`--format junit`)

`render_junit` replaces characters outside XML 1.0’s allowed range with
U+FFFD in the serialized XML. The original decision record stays unchanged.

- Root `<testsuites name="resultseal" tests="N" failures="M" errors="0">`.
- Child `<testsuite name="resultseal.replay" tests="N" failures="M" errors="0">`.
- One `<testcase classname="resultseal.replay" name="<fixture>">` per replayed
  fixture.
- Mismatched fixtures include a child
  `<failure type="MISMATCH" message="expected ...; actual ...">` whose text
  body lists `expected`, `actual`, `reason_codes`, and `fingerprint` (when
  present).

### SARIF 2.1.0 (`--format sarif`)

The SARIF document uses canonical JSON.

- `$schema`: `"https://json.schemastore.org/sarif-2.1.0.json"`
- `version`: `"2.1.0"`
- `runs`: single run with `tool.driver` (`name: "ResultSeal"`, `version`,
  `informationUri`, and sorted `rules`) and `results`. Rules are the distinct
  rule IDs used by mismatches.
- Matched fixtures emit zero results (`results: []` when all match).
- Mismatched fixtures emit `level: "error"` entries with:
  - `ruleId`: first reason code, or `"REPLAY_MISMATCH"` if none.
  - `message.text`: mismatch summary (`expected` vs `actual`).
  - `locations[0].physicalLocation.artifactLocation.uri`: POSIX fixture path.
  - `properties`: `fixture`, `expected`, `actual`, `reason_codes`, and
    `deterministic_fingerprint`.

## Structured JSON Events

Structured events are single-line canonical JSON for logs and hooks.
They omit raw payloads and timestamps. Keep secrets out of identifiers
and diagnostic messages.

### Decision Event (`resultseal.decision`)

Use `CheckResult.event(contract_name=...)` or
`BlockedObservation.event(contract_name=...)`. Both call
`build_decision_event` and retain the decision record’s fingerprint.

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
  "resultseal_version": "0.6.1",
  "source_ref": "mcp://crm",
  "tool_call_id": "toolu_01",
  "tool_name": "mcp__crm__get_customer",
  "truth_state": "empty"
}
```

`error_code` is the first blocking reason code when `decision != "sealed"`, and
`null` when `decision == "sealed"`.

### Error Event (`resultseal.error`)

Use `build_error_event(...)` when evaluation cannot run. For example,
a missing package can prevent a hook from checking a result.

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

In an error event, `blocked` means that the hook could not safely pass the
result through. There is no evaluated truth state. The [hook](../../plugins/resultseal/scripts/resultseal_hook.py)
writes its block response to `stdout` and a single-line decision or error
event to `stderr`.

