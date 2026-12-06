# CLI Contract

The executable is `resultseal`.

| Command | Purpose | Exit behavior |
|---|---|---|
| `resultseal version` | Print package version | 0 |
| `resultseal validate PATH` | Validate contracts or fixtures | 0 valid, 2 invalid input, 3 unsafe input |
| `resultseal init [SAMPLES ...]` | Scaffold a contract from a starter template or sample response(s) | 0 created or printed, 2 invalid input or invocation, 3 unsafe input |
| `resultseal check RESPONSE --contract CONTRACT` | Normalize and evaluate one response | 0 sealed, 1 blocked/unknown, 2 invalid invocation, 3 unsafe input |
| `resultseal replay FIXTURE [FIXTURE ...]` | Run deterministic fixtures and print one result each; directory arguments expand to direct YAML files | 0 if every expected outcome matches, 1 any mismatch, 2 invalid fixture, 3 unsafe fixture document |

A fixture whose expectation is `decision: rejected` matches when preparing
its input raises an error whose code (or a code it specializes) covers the
expected `reason_codes`; it is reported as `MATCH: <name> -> rejected (<CODE>)`
and the run continues.

In Markdown mode, replay prints a final summary line after the per-fixture
results, such as `20 fixtures: 20 matched, 0 mismatched`. JSON mode remains
one JSON record per fixture and has no summary line.

`resultseal replay` also accepts `--format junit` (JUnit XML with one
`<testcase>` per fixture and `<failure>` elements on mismatches) and
`--format sarif` (SARIF 2.1.0 JSON with `level: "error"` results for
mismatches and an empty `results` array when every fixture matches). Both CI
formats omit wall-clock timestamps and are byte-identical across runs; see
`docs/specs/REPORT_FORMAT.md` for their exact structure. `check` accepts only
`--format json|md`.

## Output

JSON output must have stable key ordering and no nondeterministic fields unless explicitly requested. Markdown output must show input, normalized state, claim, decision, reason codes, and evidence references. Errors must be actionable and must never be silently swallowed.

`resultseal check - --contract PATH` reads the response JSON from stdin.
The contract must remain a file path; `--contract -` is invalid.

## Contract scaffolding (`init`)

`resultseal init` creates validated v1 contract JSON either from a built-in starter template (`--template NAME`; see `--list-templates`) or by inferring `required_fields` from one or more JSON/YAML sample responses (using `-` at most once for bounded JSON on stdin). Sample inference is fail-closed: errored MCP responses (`isError: true`), HTTP statuses outside `200..399`, non-zero stdio exit codes, and empty payloads (`null`, `""`, `{}`, `[]`) exit `2`.

By default `init` writes `.resultseal/contracts/<tool>.json` (validated against path traversal, exiting `3` on unsafe tool names) and refuses to overwrite an existing file unless `--force` is passed. Use `--out PATH` to choose another destination or `--stdout` to print the contract without writing a file. Optional overrides include `--tool`, `--claim-type`, `--source-ref`, `--target-ref`, and `--not-found-sentinel`.

## CLI safety

The CLI must not accept arbitrary Python expressions, shell fragments, URLs, remote references, or dynamic imports through configuration. All input is treated as untrusted data.

