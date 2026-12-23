# Decision Log

Concise, append-only record of decisions made during the build. Newest entries at the bottom.

## D1 — 2026-08-21 — Implementation target and repository layout

The documentation archive `resultseal_claude_code_handoff/` is treated as a read-only source of truth. The ResultSeal implementation lives at this repository's root with the layout required by the handoff: `src/resultseal/`, `tests/`, `docs/`, `fixtures/`, `examples/`, `schemas/`, `pyproject.toml`, `Makefile`. The archive itself is never modified.

## D2 — 2026-08-21 — No chat-handoff files

`MASTER_BUILD_PROMPT.md` and phase prompts ask for a `STATESEAL_CHAT_HANDOFF.md` after each phase. The build directive for this session explicitly forbids creating chat handoff files or session-transfer instructions. The directive wins. Continuity is carried by `IMPLEMENTATION_STATUS.md`, `docs/test-evidence.md`, and this log instead. Deviation recorded here once; not repeated per phase.

## D3 — 2026-08-21 — pytest pin relaxed to `>=8,<10`

The handoff `pyproject.toml` pins `pytest>=8,<9`. The offline environment provides only pytest 9.0.3, so the pin as written can never pass locally. Relaxed to `pytest>=8,<10`; tests avoid pytest-9-only APIs so they also run under 8.x in CI.

## D4 — 2026-08-21 — Build via `uv build`; `python -m build` unavailable

The `build` package cannot be installed (no network). The environment provides `uv` with cached `hatchling` wheels; `uv build --offline` was verified to produce both sdist and wheel using the handoff's hatchling backend. The Makefile `build` target uses `python -m build` when available and falls back to `uv build`. CI keeps `python -m build`.

## D5 — 2026-08-21 — Fixture bundle format defined

The docs name ten `.yaml` fixtures but never define the bundle schema. Filled the gap minimally: a fixture is a single YAML document with three top-level keys — `fixture` (name, expected truth state, expected decision, expected reason codes), `contract` (inline contract object), and `observation` (kind + raw response fields for one of the three adapters). Strict structure, bounded sizes, safe-load only. Documented in `docs/fixture-format.md` when implemented in Phase 4.

## D6 — 2026-08-21 — Fingerprint definition

`deterministic_fingerprint` = `"sha256:" + hex(sha256(canonical_json(decision_record minus deterministic_fingerprint field)))`. Canonical JSON = UTF-8, sorted keys recursively, separators `,`/`:`, no NaN/Inf, integers preserved. Recorded here because REPORT_FORMAT shows the field but not its derivation.

## D7 — 2026-08-21 — PyYAML is the single declared runtime dependency

Conflict: the pyproject template sets `dependencies = []`, but all shipped fixtures are `.yaml` and CONFIG_CONTRACT permits "a restricted YAML representation" "only when a safe parser is available". Hand-writing a YAML parser was rejected (risk, scope). Decision: declare `pyyaml>=6,<7` as the sole runtime dependency — justified by THREAT_MODEL's "Safe parser only" control (`yaml.safe_load`, custom tags rejected by constructing a loader whose constructors are cleared), MIT license, no transitive dependencies, offline-installable from cache. JSON paths work without PyYAML. Every other dependency remains standard library.

## D8 — 2026-08-22 — Contract schema gains optional `min_source_version`

`contract.v1.json` permitted `freshness.mode = source_version` with no field
carrying the baseline version, yet shipped fixtures must distinguish
`revision-17` (seal) from `revision-1` (stale). Added optional string field
`min_source_version` (≤256 chars); comparison is natural ordering (digit runs
numeric, text runs lexicographic, prefix-first). A `source_version` contract
without it is `CONTRACT_INVALID`. Additive; validated against the shipped
schema in `tests/test_schemas.py`. Full rationale is embedded in this entry and in D9-D11 below.

## D9 — 2026-08-22 — Fixtures embed their contract inline

Shipped fixture YAMLs gain a top-level `contract:` block so each is
self-contained and `resultseal replay <fixture>` works standalone. No
sibling-file lookup or built-in default contracts; a contract-less fixture
loads for validation but cannot be replayed (exit 2). The ten received
fixture files are edited once for this reason; no other archive doc changes.

## D10 — 2026-08-22 — Clock injection and determinism boundary

Rules take an injected `ReferenceClock`; CLI exposes `--now ISO-8601` on
`check`/`replay` (default: current UTC, used only for max-age evaluation).
Reports and fingerprints never contain wall-clock values, so replays of the
shipped fixtures (all source_version freshness) are byte-identical; max-age
users needing replay-stable verdicts must pin `--now`.

## D11 — 2026-08-22 — Envelope identity defaults

`observation_id`/`tool_call_id` default to `obs-<12hex>`/`call-<12hex>`
derived from the payload content hash when the caller does not supply them;
`observed_at` defaults to the injected clock. None of these enter the
decision record, keeping replay deterministic.

## D12 — 2026-08-22 — Sealed truth-state convention

A sealed `not_found` claim reports truth_state `not_found` (an explicit,
provable absence); every other sealed path reports truth_state `sealed`.
This is the unique reading under which both shipped positive fixtures
(`explicit-not-found`: not_found/sealed; `complete-fresh-result`:
sealed/sealed) are simultaneously valid.

## D13 — 2026-08-22 — No target_mismatch truth state

The v1 envelope schema defines exactly one identity truth state,
`source_mismatch`; `TARGET_MISMATCH` exists only as a reason code. Rules
classify identity mismatches as `source_mismatch` and name the failing
leg(s) in reason_codes. The wrong-target fixture's expected truth_state is
normalized from `target_mismatch` to `source_mismatch` in the D9 fixture
pass, per FIXTURE_CATALOG's explicit "`source_mismatch` or
`target_mismatch`" allowance. Schema and PROTOCOL_SPEC win over fixture
prose.

## D14 — 2026-08-22 — Shipped example corrected for D8

`examples/minimal_contract.json` declared `freshness.mode=source_version`
with no baseline, which D8 defines as `CONTRACT_INVALID`. Shipping an
invalid example contradicts the acceptance requirement that "JSON schemas validate all shipped examples"; its mode was changed to `not_required` (the example
is sentinel-focused). Recorded as a one-time archive-example correction.

## D15 — 2026-08-22 — Readiness classification: READY FOR PUBLIC ALPHA

The deterministic core, three normalizers, CLI, reports, fixture matrix,
security scans, and packaging all pass their gates offline; the acceptance
checklist is fully ticked with evidence. Zero external integrations exist,
so beta is not claimable. Limitations documented in the CHANGELOG guarantee-scope paragraph.

## D16 — 2026-08-22 — Chat handoff file reinstated

Prior-session D2 forbade chat-handoff files under a directive that is no
longer active. The current CLAUDE.md mandates `STATESEAL_CHAT_HANDOFF.md`
after every session. This file now exists and supersedes D2. The stale
"standing constraints" lines in IMPLEMENTATION_STATUS.md (read-only archive
directory that has since been committed into the repo; no-handoff rule) are
corrected in the same commit.

## D17 — 2026-08-22 — Public/private documentation split

The public repository now carries only open-source-facing documentation:
the normative specs (PRODUCT_SPEC, ARCHITECTURE, PROTOCOL_SPEC,
PROMOTION_RULES, ERROR_CODES, CLI_CONTRACT, REPORT_FORMAT,
CONFIG_CONTRACT, ADAPTERS, FIXTURE_CATALOG, NON_GOALS, THREAT_MODEL),
standard community files, code, tests, schemas, fixtures, and this log.

Internal working documents — AI-assistant instructions, phase prompts,
session status/handoff/evidence logs, the requirements matrix, release and
discovery plans, research-pipeline outputs, and the acceptance checklist —
are maintained locally only and are listed in `.gitignore`. References to
those files in earlier entries below refer to local maintainer files; the
decisions themselves remain fully described here.

## D18 — 2026-08-22 — Naive `observed_at` is schema-invalid under max-age freshness

`_parse_timestamp` accepted offset-naive ISO-8601 values; the subsequent
age subtraction against the timezone-aware reference clock then escaped
`evaluate` as a raw `TypeError` instead of a classified outcome. An
observation whose `observed_at` carries no UTC offset cannot be compared
to the reference clock, so it is refused exactly like an unparseable
timestamp: blocked/unknown with reason code `SCHEMA_INVALID`. Fail-closed;
symmetric with `ReferenceClock`'s aware-only invariant. The operator-supplied
`--now` flag keeps assuming UTC for naive input (trusted invocation flag,
per D10). Found in the 2026-08-22 readability audit.

## D19 — 2026-08-22 — Redaction always precedes fingerprinting

`resultseal replay --format json --redact` stamped the fingerprint over the
pre-redaction record, printing a `deterministic_fingerprint` that did not
verify against the record beside it, and disagreed with `resultseal check`
for identical content. The record pipeline is now redact-then-fingerprint
everywhere; a redacted report's fingerprint is computed over exactly the
redacted record shown. Replay outputs with redaction change bytes relative
to 0.1.0; unredacted output is unchanged. Found in the 2026-08-22
readability audit.

## D20 — 2026-08-22 — Readability audit cleanups (no behavior change)

A senior-review pass over src/ and tests/ landed the following internal
cleanups alongside D18 and D19: the unused `kind` parameter was removed
from all normalizer handlers; `format_clock` and the fingerprint key each
have a single home (`rules.py`, `canonical.py`); `_check_str` is one
validator parameterized by error class; fixture loading threads caller
`Limits` into embedded contracts; `prepare_payload` lost its
never-supplied `limits` argument (nested payloads are documented as
package-default bounds); `expectation_matches` in `fixtures.py` is the
single definition of fixture-expectation semantics, used by both the CLI
and the fixture-matrix tests; build → redact → fingerprint is one shared
record helper; safeio's root-kind guard is a single branch; fixture
`reason_codes` no longer coerce falsy non-lists; the purity scan lost an
identity helper; and minor typing/comment fixes landed in `contracts.py`,
`errors.py`, and two test files. All three gates (ruff, mypy strict,
pytest) run clean after each individual change.

## D21 — 2026-08-23 — Shipped examples corrected and made runnable

The acceptance requirement "JSON schemas validate all shipped examples"
was met only nominally: `tests/test_schemas.py` skipped exactly the two
raw-response examples, and neither worked through its adapter.
`examples/http_empty.json` carried its body under `response_body`, a field
name no adapter reads, so the envelope's content hash covered null instead
of the empty body the example is about; the field is renamed to `body`.
`examples/mcp_result.json` lacked `source_ref`/`target_ref`, so it could
not normalize at all; identity fields consistent with its payload are
added. New `examples/customer_contract.json` pairs with both, making
`resultseal check examples/... --contract examples/...` runnable end to
end (sealed for the MCP result, blocked/empty for the HTTP 200). Example
validation is strengthened from skip to assertion: every response example
must normalize into an envelope satisfying
`schemas/observation-envelope.v1.json`. This extends D14's precedent:
shipping an example that contradicts the implementation's own validation
undermines the acceptance evidence, so examples are corrected once,
recorded here. README install instructions changed to source install until
the package is published to PyPI.

## D22 — 2026-08-23 — Integration lessons: json body wrapper and body-less effect claims

The first production integration (a cron agent gating LinkedIn API
results) surfaced two adapter-level lessons. Neither changes engine
behavior; both are now pinned as executable documentation.

1. The most common integration mistake is passing the payload object as
   the whole `kind: json` input. The adapter reads only `body`, so the
   observation is empty and blocks as `EMPTY_WITHOUT_NOT_FOUND_SENTINEL`
   — fail-closed, but the code does not name the mistake. Pinned by
   `fixtures/bare-json-payload.yaml`; a JSON-adapter section in
   ADAPTERS.md now states the rule: top-level input fields are
   observation metadata, never the payload.
2. Body-less success protocols (HTTP 204 DELETE) produce empty
   observations, which can never support an effect claim — correctly
   blocked (`fixtures/empty-body-effect.yaml`). The integration pattern
   is to record the structural fact that did occur (the HTTP status) as
   the payload with an `evidence_refs` reference, letting an
   `effect_observed` contract seal on real evidence
   (`fixtures/effect-with-recorded-facts.yaml`). ADAPTERS.md documents
   this as "never fabricate semantics; record facts."

Both fixtures replay green through the existing fixture matrix; no
source change was required, which is itself the finding: the engine
already drew the right line in both cases.

## D23 — 2026-09-01 — Hardening core decision invariants, model immutability, and canonical serialization

A deep code audit identified and resolved five safety edge cases:

1. `ClaimType.NOT_FOUND` previously bypassed sentinel validation when evaluated against populated payloads, leading to false-positive `SEALED` decisions for existing entities. `evaluate()` now strictly blocks non-sentinel matches as `EMPTY_WITHOUT_NOT_FOUND_SENTINEL`.
2. `TransportState.DISPATCHED` was omitted from transport checks, allowing in-flight/unexecuted dispatches with attached payloads to bypass transport checks. It is now blocked as `NO_DISPATCH`.
3. `ObservationEnvelope.metadata` passed direct mutable dicts to the dataclass; `__post_init__` now converts any `Mapping` to an immutable `MappingProxyType`.
4. `FreshnessMode.MAX_AGE_SECONDS` evaluated `age = clock.now - observed` and passed negative age (`observed` in the future) as `<= max_age_seconds`. Future timestamps are now rejected as `STALE_OBSERVATION`.
5. Canonical JSON now normalizes float `-0.0` to `0.0` to eliminate content-hash divergence for mathematically equivalent floating-point zeros.

## D24 — 2026-09-11 — Transport failures fail closed as unknown observations

Structured bodies returned with failed HTTP statuses are transport evidence,
not domain evidence. A non-2xx/3xx response therefore evaluates as
blocked/`unknown` with reason code `TRANSPORT_FAILED`, regardless of
error-shaped JSON such as a `not_found` code or message. The HTTP 404 regression
fixture (`fixtures/http-404-structured-error.yaml`) pins this boundary and prevents
error-body text from being promoted to a domain `not_found` claim.


## D25 — 2026-10-15 — `observed_at` falls back to the clock only when absent

D11 defaults `observed_at` to the injected clock when the caller does not
supply one. The adapter implemented this as "when not a string", so an
unquoted YAML timestamp — which PyYAML loads as a `datetime` — was silently
replaced by the reference clock. Under `max_age_seconds` freshness that made
an arbitrarily old observation evaluate as fresh and seal: a fail-open
path. The fallback now applies only when the field is absent. A
`date`/`datetime` value is rendered with `isoformat()` (aware values keep
their offset; naive values stay naive and are refused under D18), and any
other non-string value is `SCHEMA_INVALID`.

## D26 — 2026-10-15 — Public in-process API

Every framework example re-implemented the same pipeline — load contract,
build a clock, `normalize`, `evaluate`, compare the decision, raise — and
the README's Python snippet needed six imports from internal modules.
`resultseal.api` (re-exported from the package root) is now the supported
in-process entrypoint:

- `check(raw, contract, *, now=None, limits=None) -> CheckResult` applies
  the same input bounds the CLI applies to files, then the adapter and the
  pure rules. A blocked decision is a return value, never an exception.
- `seal(...)` returns the payload only when sealed and otherwise raises
  `BlockedObservation`, which deliberately does not subclass
  `ResultSealError` (that hierarchy means invalid or unsafe input).
- `CheckResult.record()` is byte-identical to `resultseal check --format
  json` for the same input and clock (pinned by `tests/test_api.py`).

Like `cli.py`, `api.py` is an entrypoint and may read the wall clock once
when `now` is omitted; the D10 boundary for `rules.py` is unchanged. The
package version now has a single home, `src/resultseal/_version.py`, read
by hatchling, and the wheel ships a `py.typed` marker.

## D27 — 2026-10-15 — Rejection fixtures replay as MATCH

`decision: rejected` fixtures assert that input preparation refuses the
input. When it did, `resultseal replay` let the error escape, printing it on
stderr and exiting 3 — so the expected outcome was reported as a failure,
and `resultseal replay fixtures/*.yaml` stopped at `unsafe-input.yaml`
without replaying the fixtures after it. A refusal whose code covers the
expected reason codes (directly or through the error hierarchy) is now a
MATCH and the run continues; a refusal with the wrong code is a MISMATCH
(exit 1). Exit 3 keeps its CLI_CONTRACT meaning for fixture documents that
are themselves unsafe. JSON output for a rejection is
`{"decision","fixture","reason_codes"}`, as there is no decision record.

## D28 — 2026-11-09 — Close promotion and input-limit gaps

Nested JSON strings in JSON, HTTP and stdio observations used `json.loads`
directly, bypassing the safe loader's depth and node limits. They now use
`load_json` under default limits, matching the existing nested-YAML policy.
Syntax failures still become blocked/parse_error; limit violations raise
`LIMIT_EXCEEDED`. JSON NaN/Infinity constants are parse failures, and non-finite
numbers (including overflow such as `1e999`) are `SCHEMA_INVALID` at the input
bounds walk. Mapping-based contract loads now run that same bounds walk.

MCP `outputSchema.required` omissions were recorded in metadata but ignored by
evaluation. They now block at the completeness step as partial with
`MISSING_REQUIRED_FIELD`, including when structured content is not an object.
This is a top-level required-field check, not full JSON Schema validation.

An explicit null `observed_at` no longer falls back to the clock; it is
`SCHEMA_INVALID`. Only an omitted key gets the clock fallback promised by D25.
The browser port follows these boundaries and has parity regression cases.

## D29 — 2026-11-09 — Describe the shipped boundary and plan discovery from evidence

README and Pages now lead with Python tool-result validation and explain that
seals establish contract compliance. MCP checks only top-level required fields;
the package does not implement all of JSON Schema. README test claims now match
the framework-free guard tests actually run by CI. Pages gains a description,
canonical URL, social summary metadata and static introductory text. Its button
contrast is increased and the decorative colored shadow removed.

Community guidance links current primary sources, names concrete response shapes
and sets a month-long adoption experiment. The old HN paste-ready intro was
removed because HN forbids generated and AI-edited posts. The server-only MCP
listing recommendation was removed because ResultSeal is a library. No social
posts, directory submissions or claimed ranking improvements are part of this
change. GitHub metadata can describe the same boundary without a release.

## D30 — 2026-11-09 — Development checks use the selected Python

`make all` found a global `mypy` script whose interpreter could not import mypy,
while the venv's `python -m mypy` passed. Lint and typecheck now use `python -m`
so installing the dev extra and selecting a venv selects the tools' interpreter
as well. Build uses `python -m build` without the alternate `uv build` fallback;
a failed build must remain a failed gate. This adds no dependency.

## D31 — 2026-11-09 — Exclude local agent files from source distributions

Artifact inspection found local, untracked `.agents`, `.claude`, `.codex`,
`.mcp.json` and `AGENTS.md` in the sdist: they were not covered by existing
ignore rules. Add an explicit sdist exclusion for those paths and `.ignore`.
This keeps local agent configuration out of published source archives without
changing the maintainer's files or relying on global ignore configuration.
The wheel remains limited to `src/resultseal`.

## D32 — 2026-11-09 — Refuse unencodable Unicode and classify decoder failures

JSON accepts escaped lone surrogates into Python strings, but ResultSeal's
canonical format requires UTF-8. Structured payloads containing those strings
raised an unclassified UnicodeEncodeError; nested JSON strings could seal with
an unencodable payload because only the original JSON text was hashed. The
bounds walk now checks string values and string keys for UTF-8 encodability,
refusing lone surrogates as SCHEMA_INVALID. Valid supplementary Unicode remains
valid. Canonical serialization also catches errors from its UTF-8 encoding step.
The browser uses the equivalent Unicode code-point check.

Python's JSON decoder can raise a plain ValueError when an integer exceeds its
configured conversion limit. The loader now maps decoder ValueError to
PARSE_FAILED, as it already did syntax and encoding errors. No global integer
limit is changed in production. Nested parse failures still block through the
existing parse_error rule; invalid outer documents retain CLI exit 2.

## D33 — 2026-11-09 — Prepare the promotion-boundary fixes as patch release 0.2.1

The fixes merged in PR #28 are on master and in the live playground, but pip
users still receive 0.2.0. Prepare 0.2.1 by updating the single version constant
and dating the existing unreleased changelog. This release adds no new API,
contract schema, exit code or dependency; it corrects promotion and parsing
behavior already promised by the package. Publication requires separate user
approval because pushing the release tag triggers the PyPI/GitHub release job.

## D34 — 2026-11-09 — Publish and verify 0.2.1 with explicit approval

The user approved merging PR #29 and publishing 0.2.1. Tag `v0.2.1` points at
`67384ab`; the existing Publish workflow passed its Python 3.11–3.14 gates,
built and checked the distributions, then published to PyPI and GitHub.
A fresh Python 3.14 environment installed `resultseal==0.2.1` from public PyPI,
confirmed runtime/distribution versions, replayed all 19 fixtures and passed
the Unicode/numeric error smoke checks. Downloaded wheel/sdist hashes match
PyPI's metadata; package source files and README match the tagged source, and
local agent files are absent from the source archive. No social posts were
made, and no search-ranking improvement is claimed from this release.

## D35 — 2026-11-09 — Correct dependency claims in share previews

The SVG preview source and GitHub's currently uploaded preview both claimed
zero dependencies, contradicting the declared PyYAML runtime dependency. The
source now says one dependency, uses concrete tool-result validation copy and
reuses the same PNG logo as README/Pages instead of duplicating an older mark.
Export a 1280×640 PNG and point Pages Open Graph/large-card metadata at it, with
explicit dimensions and alt text. The existing uploaded GitHub preview is a
separate repository setting; updating Pages metadata does not replace it.
The discovery guide records that setup step and GitHub's image requirements.

## D36 — 2026-11-23 — Release 0.3.0 with the agent plugin

The user asked to publish the newest stable release and to have Claude Code
and Codex install it without a manual step. 0.3.0 is a minor release because
it ships the Claude Code / Codex plugin; the Python package's promotion rules,
reason codes, contract schema and CLI exit codes are unchanged. The plugin's
manifest versions follow the package version so both hosts see one release.
When `resultseal` is not importable, the hook reruns itself through
`uv run --with "resultseal>=0.3,<1"`, which fetches the package from PyPI on
first use. This network access lives in the plugin's hook, not the core
package. Any failed rerun, including a failed fetch, produces a block
decision, because both hosts pass a result through when a hook errors.

## D37 — 2026-12-01 — Contracts may carry `$schema`

Contract documents may include a string `$schema` hint for editor validation.
The hint is accepted and ignored by evaluation, serialization, and
fingerprinting; all other unknown fields remain invalid.

## D38 — 2026-12-06 — Release 0.4.0: contract scaffolding, tool wrappers, and CI/observability output

0.4.0 is a minor release focused on developer ergonomics, CI adoption, and
structured observability while keeping the core promotion rules, reason codes,
contract schema v1, offline/no-network guarantee, and single runtime dependency
(`PyYAML`) unchanged:

- **Contract scaffolding (`src/resultseal/scaffold.py`, `resultseal init`)**:
  Generates validated v1 contract JSON from five built-in starter templates
  (`github-issue`, `github-pr`, `postgres-query`, `http-json`, `not-found`) or
  by fail-closed inference across one or more JSON/YAML/stdin sample responses.
  Refuses errored/empty samples (`exit 2`), existing destinations without
  `--force` (`exit 2`), and path-escaping tool names (`exit 3`).
- **Drop-in Python wrappers (`src/resultseal/wrappers.py`)**: Exports
  `seal_tool`, `seal_mcp_result`, `check_mcp_result`, and `mcp_adapter_input`
  from the package root without adding any framework or MCP SDK dependency.
  `@seal_tool` supports sync and async callables while preserving signature,
  docstring, and annotations for framework decorators.
- **CI and observability output (`report.py`, `api.py`, `cli.py`,
  `resultseal_hook.py`)**: Adds deterministic `--format junit` and
  `--format sarif` (SARIF 2.1.0) output to `resultseal replay`, exposes
  `CheckResult.event()` / `BlockedObservation.event()` (`resultseal.decision`
  and `resultseal.error` events without raw payloads or wall-clock timestamps),
  and emits single-line canonical JSON decision/error events to `stderr` from
  the Claude Code / Codex `PostToolUse` hook while preserving its `stdout`
  block protocol.
- **Version alignment**: Package (`_version.py`), Claude Code and Codex plugin
  manifests, and Pages JSON-LD metadata advance to `0.4.0`; the hook's `uv`
  requirement advances to `resultseal>=0.4,<1`.

## D39 — 2026-12-15 — MCP adapter reads text from the `content` array

A standard MCP `CallToolResult` carries its text in `content`, a list of typed
blocks, not in a flat `text` key. The MCP adapter now joins the `text` of every
`type: "text"` block with `"\n"` when `text` is absent, and uses the result as
the payload and hashed content. Non-text blocks are ignored, a flat `text`
still takes precedence, and an empty or text-free `content` array stays an
empty observation. `isError: true` blocks as `PROTOCOL_CONFLICT` as before.
The playground adapter mirrors the rule.

## D40 — 2026-12-19 — Keep the Stripe and kubectl observations distinct

The Stripe list envelope has fields but lacks the required customer ID and
email, so the result is partial. The kubectl command returns empty stdout,
so its result is empty. Both block. The catalog and replay suite keep both
examples to show why a successful request alone cannot establish absence.

## D41 — 2026-12-19 — Reject ambiguous inputs before promotion

JSON and YAML keys must be unique. A later duplicate could otherwise replace
the field that determines the decision. A supplied MCP error flag must be
boolean, and its schema’s required list must contain strings. Conflicting HTTP
response targets are invalid. Wrappers preserve reported identity and freshness
when present and reject conflicts with explicit references. The hook uses the
same MCP helper as Python callers.

Blank text provides no observation and blank references provide no evidence.
Zero and false remain valid JSON values. Preclassified blocking states cannot
be overridden by supplying a different payload. A default timestamp preserves
the injected clock’s microseconds so a zero-second age limit works exactly.

## D42 — 2026-12-19 — Separate fixture rejection from a blocked decision

A rejection fixture tests input preparation, even when it includes a contract.
Successful preparation is a mismatch. It has no decision or fingerprint.
An actual rejection has a code and no truth state. This keeps a blocked
evaluation from passing a test intended to exercise the loader or adapter.
JSON reports redact named fields before computing a fingerprint. Markdown
also honors redaction of tool and target names. JUnit replaces characters
that XML 1.0 cannot represent.

## D43 — 2026-12-19 — Keep the first example independent of the checkout

The README starts with a complete in-memory example. Its Python snippets run
in order in an empty directory. Catalog and HTML checks compare actual fixture
names and outcomes even without Node. The browser explains its verdict using
the same text as the reason-code list. The scaffolder links editors to the
public contract schema on GitHub. Loading a contract never fetches that URL.

## D44 — 2026-12-19 — Keep source archives free of local caches

A local build included `.impeccable/hook.cache.json` even though Git ignored
it via `.git/info/exclude`. Exclude both `.impeccable/` and `graft/` in the
source distribution configuration. D31 still excludes local agent directories.
The wheel continues to contain only the Python package and distribution metadata.

## D45 — 2026-12-19 — Preserve time precision and CI failure semantics

A browser date truncated a future observation by one microsecond and accepted
it at a zero-second age limit. Compare integer microseconds in the browser
using the same six fractional digits that Python retains. A missing or
malformed fixture document exits before rendering a CI report. Regression
tests keep the distinction between that error and a completed suite with a
mismatched expectation.

## D46 — 2026-12-19 — Reuse the Stripe fixture in the playground

The Stripe example from [#71](https://github.com/sx4im/resultseal/pull/71)
uses the same response and required fields as the existing list fixture.
The list has metadata but no customer ID or email. Its result is partial
and blocked. Adding a browser entry leaves the fixture count unchanged.

## D47 — 2026-12-19 — Require compatible MCP checks in the plugin

With ResultSeal 0.4.0 installed, a guarded response containing a string
`"false"` for `isError` and otherwise complete customer data passed the
hook. The 0.5 plugin checks for a compatible 0.x package before processing
guarded results and reports an upgrade instruction for 0.4.0. The uv
fallback requests the same range. Projects without a matching contract
retain their existing behavior.

## D48 — 2026-12-19 — Keep the selected example and verdict in sync

The playground uses a native picker for its twelve examples. A saved URL
selects the same example on desktop and mobile. Reset restores both input
documents. Editing either hides the old verdict until the inputs match
the last evaluation or the user evaluates them again. The page follows
the system color preference and needs no additional runtime dependency.

## D49 — 2026-12-19 — Test installed integrations separately

Run the seven example scripts in separate environments with their optional
dependencies on pull requests that change the examples, public integration
points, or package version. Each script must run successfully and report
the expected reason for blocking an empty observation. Core tests still
run without any framework, model service or credentials. Windows CI covers
the packaged CLI and hook tests alongside the Linux Python matrix.

## D50 — 2026-12-19 — Show both edges of a freshness window

The example from [#72](https://github.com/sx4im/resultseal/pull/72)
fixes the reference clock and changes only the observation timestamp.
It shows that the 60-second maximum age is inclusive. An older record
and a timestamp in the future both fail the same freshness requirement.

## D51 — 2026-12-19 — Compare release metadata to the package

Both plugin manifests can agree on a stale version. Compare them to the
imported package version. Parse the playground's existing JSON-LD and
check the source-code entry against that same version. The checks run
offline, even before the package has reached a registry.

## D52 — 2026-12-19 — Limit error details sent to the agent

The [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/tools/#handling-errors-in-function-tools)
example uses the tool's error callback. It passes through the truth state
and reason codes in a `BlockedObservation` and uses a fixed generic message
for other exceptions. The example invokes the tool directly. The SDK is
an optional example dependency and stays out of the core installation.

## D53 — 2026-12-21 — Compare the reported target with the requested customer

Resolve HTTP target aliases before comparing the tool's reported target
to an explicit decorator argument. Response metadata still takes priority
over the requested URL. The contract supplies a fallback only for omissions.

Each standalone example checks a fixed request for customer 42. The observed
label comes from the returned record's string ID. Missing or invalid IDs
cannot stand in for the requested customer. The examples stay runnable
under `python -I`, which excludes sibling scripts from the import path.

## D54 — 2026-12-21 — Require evidence for outcomes and align observation adapters

An `effect_observed` or `task_complete` contract always requires evidence.
Omission selects that default. An explicit false is an invalid contract.
The MCP helpers take independently verified references from the caller.
A reference identifies evidence. The caller still verifies its meaning.

Use the same interpretation of successful MCP text for check, init,
wrappers and the playground. Decode an object or array before checking
its fields. Reject malformed or duplicate-key JSON and ambiguous aliases.
The content hash and derived IDs for these text results can change. Require
an explicit JSON format for serialized command samples during inference.

Convert temporal payload values to ISO strings after evaluation so that a
date cannot satisfy a string sentinel by accident. Reject overflowing time
zone offsets before the date parser can normalize them. Match Python's
whitespace and decimal-digit handling in the playground.

## D55 — 2026-12-21 — Check populated fields, exact values and large JSON responses

Keep `required_fields` as a presence check. Support two optional v1
settings for cases where the presence of a key is insufficient. A key in
`non_empty_fields` must have a usable value. A key in `required_values`
must equal the named boolean or string, with matching type. Apply field
checks after freshness and before effect evidence. Check missing keys
first, then empty values, then mismatches. All three block as `partial`.
Omit empty settings when serializing to preserve existing contracts.

This addresses [unfinished reads](https://github.com/sx4im/resultseal/discussions/43)
and [empty results inside an object](https://github.com/sx4im/resultseal/discussions/45)
without guessing how a backend paginates. The caller still needs to collect
every page and verify the meaning of a terminal status.

For [large JSON responses](https://github.com/sx4im/resultseal/discussions/44),
offer `parse_json_body` for objects and arrays. Bound the document before
decoding and each field after decoding. Preserve normal limits on strings
in the envelope and the existing distinction between invalid input and a
blocked decision.

## D56 — 2026-12-21 — Respect unfinished MCP calls and validate hook events

For MCP calls, accept an omitted result type for older servers. An
explicit result type other than `complete` cannot support a claim. Block
with `PROTOCOL_CONFLICT`, preserving the actual error flag. This covers
[MCP requests for more input](https://modelcontextprotocol.io/specification/2026-07-28/server/tools#input-required-tool-results)
without starting a retry.

Validate supplied content blocks before choosing the payload. Bound the
number of SDK blocks and their combined text before joining. Preserve
reported identity, time and version from SDK attributes. Use structured
content once when the server also sends a serialized copy.

The hook caps the complete host event at 1 MiB of UTF-8 to allow room
for arguments and escaped content. Reject ambiguous routing before
contract lookup, then reject duplicate keys for guarded tools. The hook
never treats references supplied by a tool as independent verification.

## D57 — 2026-12-21 — Exercise caller requirements in the shared customer example

Use the returned customer ID twice for independent checks. The guard derives the target from it and the contract compares the exact ID in the body. An empty name is insufficient even when its key is present. Test completion and absence with their own contracts so neither inherits unrelated customer requirements.

## D58 — 2026-12-21 — Keep timestamp and contract copies faithful

Guard the exact calendar timestamp before parsing it. Normalizing a malformed
UTC offset or truncating a fraction can put an observation on the wrong side
of a freshness boundary. Accept meaningful precision through microseconds,
including equivalent trailing zeros, and require whole-second offsets. Check
YAML scalars before their original precision disappears. Apply the same
rules to the browser's offset-aware timestamps.

Keep the immutable expected values on a contract while letting `asdict`
export its own JSON-compatible dictionary. Rebuild copies through the v1
constructor so validation and the read-only snapshot survive a round trip.

## D59 — 2026-12-21 — Type-check the same files locally and before publication

Define the default strict mypy targets once in `pyproject.toml`. Run that
check from Make, CI and the release gate so tests and the plugin helper
receive the same checks as the Python package. Limit missing stub exceptions
to PyYAML and the test-only jsonschema library. Keep framework dependencies
in their separate example environments.

## D60 — 2026-12-21 — Compare a single change across Python, fixtures and the playground

Show two order responses with identical bodies. Only the source revision
changes. Keep the README quickstart runnable from an empty directory and
match the site example to it. Both examples also run through replay.
Describe the limits of labels, absence signals, pagination and separately
verified evidence. Provide a direct fixture submission path.

Place the verdict before the editors and remove it when inputs change.
Keep examples navigable by keyboard. Preserve the difference between
integer JSON tokens and decimal or exponent spellings for integer-only
fields. A browser without the YAML adapter must direct users to the CLI
without predicting an exit code.

## D61 — 2026-12-21 — Keep piped records readable across system encodings

Command-line records and diagnostics use UTF-8 even when the platform
defaults to a legacy code page. Leave redirected Python streams alone.
The plugin passes the original host bytes to its delegate and checks both
returned streams before forwarding either. An invalid encoding produces one
block with a diagnostic. The host still needs a working `python3` launcher.

## D62 — 2026-12-21 — Package ResultSeal 0.6.0 with an explicit migration path

Keep the v1 schema and the existing exit codes. Use a minor release for
the two optional field checks, the JSON body helper and the stricter
evidence requirement. Document migration in the release notes. Require
the plugin helper to support unfinished MCP calls and the new checks.
Version the playground assets alongside the package to keep cached clients
consistent. Match the exact version in a nonempty changelog section before
publishing artifacts.

## D63 — 2026-12-21 — Use the same midnight on every supported Python version

Reject an hour of 24 before parsing an observation or CLI reference time.
Python 3.14 can normalize that spelling to the next day, which made the
same input eligible for a seal on only one supported interpreter. Keep
the shared hour range 00 through 23. Represent the start of the next
day as midnight on its own date. The playground already enforces this
range. The observation blocks with `SCHEMA_INVALID` and a bad `--now`
argument exits 2.

## D64 — 2026-12-21 — Compare revision digits independently of the installed Unicode database

Use the 77 sets of ten decimal digits in Unicode 18.0 when ordering
source versions. Interpreter databases disagree on newer scripts. For
example, one Python version treated the Kawi digit nine as text and
accepted it against a minimum revision of ten.

Keep the zero code points in the offline rules and browser code. Test every
set against ASCII in both directions. Numeric ties preserve the original
versions in records. Mixed text and numeric runs retain their existing
code point comparison. Neither runtime needs a network lookup.

## D65 — 2026-12-21 — Require the corrected freshness checks in the 0.6.1 hook

A hook running with a 0.6.0 package can still accept an ambiguous
timestamp or a stale Unicode revision. Check the patch version as well as
the minor release. Use the same minimum of 0.6.1 for the installed helper,
the fallback command and the installation guidance. Keep the existing
upper bound below 1.0. Update the package before the plugin.

Keep the 0.6.0 tag and artifacts intact. Publish the two freshness
corrections in 0.6.1 with their regression tests and upgrade notes.

## D66 — 2026-12-21 — Keep the package requirement together on small screens

Give the quoted package requirement its own inline box. On a small
screen the browser can break the installation command before the package
name and preserve the complete version range. The copy button still reads
the same plain text, including one space before the opening quote.

## D67 — 2026-12-21 — Describe the checks a response must pass

The repository description names freshness, target identity and required
fields. An HTTP 200 response can still contain an application error. The
contract determines whether that response supports the claim.

Run `resultseal replay fixtures/slack-ok-false-200.yaml` from the checkout.
The response contains `"ok": false` and no `channel`. Requiring `channel`
blocks it with `MISSING_REQUIRED_FIELD`. Removing that requirement lets
the same body pass. Replacing it with `"required_values": {"ok": true}`
blocks the response with `REQUIRED_VALUE_MISMATCH`.

## D68 — 2026-12-23 — Search examples without changing the current evaluation

The playground now has 16 examples. Replace D48’s native selector with a
searchable list that shows each example’s expected outcome. Filtering and
moving through the list leave the editors and URL alone until the user
chooses an example. Escape cancels the search. Tab moves to the next control.

Keep the textareas authoritative for evaluation and copying. Highlight JSON
in a separate, noninteractive layer built from text nodes. Above 32,768 UTF-16
code units, show plain text to limit rendering work. The evaluation limits
stay the same. Serve Geist and Geist Mono with the page so it makes no
requests to a font service.
