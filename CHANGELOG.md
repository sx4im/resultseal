# Changelog

## [0.6.1] — 2026-12-21

This patch fixes two freshness checks that could give different answers
for the same observation across Python versions and the playground.

- **Midnight.** Python 3.14 could accept `24:00` and roll it into the next
  day. All supported versions now block that observation with `SCHEMA_INVALID`
  when checking age. A CLI `--now` with hour 24 exits 2. Write midnight as
  `00:00` on the following date.
- **Revision numbers.** A newer script's digit nine could count as text
  and pass a minimum revision of ten. Python and the playground now use
  the same 770 decimal digits for numeric comparison.

Run `python -m pip install --upgrade "resultseal==0.6.1"` in the environment
that runs your checks. Upgrade the Python package before updating the
Claude Code or Codex plugin. The 0.6.1 hook requires `resultseal>=0.6.1,<1`.
Recheck any cached decisions that depended on these inputs.

Coming from 0.5.1 or earlier? Review the
[evidence requirement for writes and completion](https://github.com/sx4im/resultseal/blob/v0.6.1/docs/specs/CONFIG_CONTRACT.md#upgrading-existing-v1-contracts)
and [the other changes in 0.6.0](https://github.com/sx4im/resultseal/releases/tag/v0.6.0).

## [0.6.0] — 2026-12-21

Compare two cached [shipping responses](https://sx4im.github.io/resultseal/?preset=stale_revision).
Both identify the right order and say it shipped. Revision 9 is too old.
[Revision 12](https://sx4im.github.io/resultseal/?preset=fresh_revision)
satisfies the same contract.

### Upgrading from 0.5.1

Install with `python -m pip install --upgrade "resultseal==0.6.0"` and
update the Claude Code or Codex plugin together with the package. The new
hook requires `resultseal>=0.6,<1`. Replay your contracts before rollout.

- **Writes and completion now require evidence.** For `effect_observed` and
  `task_complete`, remove an explicit `effect_evidence_required: false`
  or set it to `true`. An explicit false is invalid (exit 2). Missing
  verified references block with `UNVERIFIED_EFFECT` (exit 1). Pass
  `evidence_refs` on the observation or as a keyword to the MCP helper
  after independently checking the outcome. See the [migration guide](https://github.com/sx4im/resultseal/blob/v0.6.0/docs/specs/CONFIG_CONTRACT.md#upgrading-existing-v1-contracts).
- Successful MCP text containing a JSON object or array is decoded
  consistently by `init`, `check`, Python helpers and the playground.
  Structured content takes priority. Malformed object or array text and
  duplicate keys are rejected. Content hashes and derived IDs can change.
  For serialized command output, specify `output_format: json` when
  inferring and checking a contract.
- Contract schema v1, CLI exit codes, Python 3.11+ and the single runtime
  dependency, PyYAML, remain in place. Install 0.6 or later before using
  the new fields.

### Added

- `non_empty_fields` rejects null, blank text and empty collections with
  `EMPTY_REQUIRED_FIELD`. Zero and false count as populated. Existing
  `required_fields` still checks presence. [Discussion #45](https://github.com/sx4im/resultseal/discussions/45)
- `required_values` compares top-level fields to exact strings or booleans.
  Use it to [block a partial page](https://sx4im.github.io/resultseal/?preset=orders_first_page)
  or [check a terminal job status](https://sx4im.github.io/resultseal/?preset=task_running).
  A mismatch returns `REQUIRED_VALUE_MISMATCH`. The caller still needs
  to collect earlier pages. [Discussion #43](https://github.com/sx4im/resultseal/discussions/43)
- [`resultseal.parse_json_body`](https://github.com/sx4im/resultseal/blob/v0.6.0/docs/specs/ADAPTERS.md#large-json-bodies-in-python)
  parses larger JSON objects and arrays under document and per-field
  limits. Direct strings keep their previous limit. [Discussion #44](https://github.com/sx4im/resultseal/discussions/44)
- Five more replay cases cover stale and fresh revisions, a paginated
  response, a running job and JSON in an MCP text block. The playground
  displays the verdict above the editors and supports keyboard evaluation.

### Fixed

- HTTP decorators compare the resolved target with the explicit target.
  All eight framework examples check the returned customer ID and name.
- MCP calls requesting more input or reporting another unfinished result
  block with `PROTOCOL_CONFLICT`. SDK responses retain observed identity
  and freshness. Ambiguous content and malformed blocks are rejected.
- Age checks reject invalid offsets and precision that would change the
  observed instant. YAML dates in accepted payloads become ISO strings.
- The CLI and plugin preserve UTF-8 output on legacy pipes. The plugin
  bounds host events to 1 MiB and rejects ambiguous routing and duplicate
  keys in guarded results.

## [0.5.1] — 2026-12-19

This patch adds two runnable examples and checks that the package, plugins
and website advertise the same version. The core decision rules, CLI exit
codes and runtime dependencies are unchanged from 0.5.0.

- Run [the OpenAI Agents SDK example](https://github.com/sx4im/resultseal/blob/v0.5.1/examples/openai_agents_tool_guard.py)
  without a model or API key. A blocked lookup returns its reason code.
  Other exceptions return a generic message. The integration now runs
  alongside the other seven frameworks in CI.
  [#75](https://github.com/sx4im/resultseal/pull/75) adds a test for the
  installation instructions and the message an agent receives.
- Try [the freshness example](https://github.com/sx4im/resultseal/blob/v0.5.1/examples/freshness_window.py)
  to see why a record aged exactly 60 seconds passes a 60-second limit.
  Older records and future timestamps are blocked. Thanks to @Dimpi79
  for [#72](https://github.com/sx4im/resultseal/pull/72).

## [0.5.0] — 2026-12-19

### Upgrading from 0.4.0

Install the package and update the plugin together. Use
`python -m pip install --upgrade resultseal` in the Python environment that
runs your tools. The plugin blocks guarded calls on an incompatible package.
For existing contracts, replay your examples before rollout. Ambiguous inputs
that previously passed can now be blocked or rejected. Version 1 contracts,
the CLI exit codes and the single runtime dependency remain in place.

### Added

- Replay cases for empty kubectl output and a Stripe list with no customers
  ([#64](https://github.com/sx4im/resultseal/pull/64), [#65](https://github.com/sx4im/resultseal/pull/65)).
- A [Stripe playground example](https://sx4im.github.io/resultseal/?preset=stripe_empty_list)
  shows why an HTTP 200 list response can lack the requested customer fields
  ([#71](https://github.com/sx4im/resultseal/pull/71)).
- The playground offers a native example picker, reset controls,
  and light and dark themes. Editing an input hides the previous verdict
  until you run the check again.
- The MCP adapter reads text blocks in standard content arrays
  ([#66](https://github.com/sx4im/resultseal/pull/66)).
- Self-contained quickstarts, a field-by-field contract reference and a
  contributor walkthrough. Automated checks compare the catalog and
  playground outcomes with the fixture files.

### Fixed

- Reject duplicate document keys, invalid MCP flags and schema requirements,
  conflicting HTTP target labels and blank evidence references. Blank text
  cannot support a claim. Existing blocking states remain blocked.
- Preserve timestamp precision and reported identity, version and freshness
  through Python wrappers. The hook uses the installed MCP helper.
- Distinguish a preparation error from a blocked result in replay. Report
  unexpected preparation success as a mismatch and continue the suite.
- Honor redaction for Markdown identifiers and JSON rejection output. Keep
  JUnit reports valid when names contain XML-incompatible characters.
- Align browser validation with the Python checks for ambiguous inputs.
  Generated contracts point to the schema in the public repository.
- Exclude local tool caches from the source distribution.

## [0.4.0] — 2026-12-06

### Added

- Contract scaffolding via `resultseal init` (`src/resultseal/scaffold.py`):
  five pure-data starter templates (`github-issue`, `github-pr`,
  `postgres-query`, `http-json`, `not-found`), `--list-templates`, fail-closed
  inference from one or more JSON/YAML/stdin (`-`) sample responses, path-safe
  writing to `.resultseal/contracts/<tool>.json`, and `--out` / `--stdout` /
  `--force` flags (D38).
- Zero-dependency Python tool and MCP wrappers exported from the package root
  (`src/resultseal/wrappers.py`): `@seal_tool` (sync and async, preserving
  signature/doc/annotations for framework decorators), `seal_mcp_result`,
  `check_mcp_result`, and `mcp_adapter_input` (D38).
- CI-native `resultseal replay` output formats (`--format junit` for JUnit XML
  and `--format sarif` for SARIF 2.1.0), deterministic and wall-clock-free
  (D38).
- Structured canonical JSON decision and error events (`resultseal.decision`,
  `resultseal.error`) via `build_decision_event`, `build_error_event`,
  `CheckResult.event()`, and `BlockedObservation.event()`, plus single-line
  canonical JSON stderr event logging in the Claude Code / Codex `PostToolUse`
  hook (`plugins/resultseal/scripts/resultseal_hook.py`) while preserving the
  stdout block protocol (D38).
- CLI ergonomics: `resultseal check - --contract PATH` for bounded JSON reads
  from stdin (PR #53), directory expansion for `resultseal replay fixtures/`
  (PR #52), per-run replay summary counts in Markdown output (PR #49), and
  expanded CLI help descriptions (PR #50).
- Optional string `$schema` editor validation hint in v1 contract documents
  (D37, PR #51).
- Slack HTTP 200 `ok: false` fixture (`fixtures/slack-ok-false-200.yaml`, PR
  #48), bringing the shipped fixture suite to 20 cases.
- GitHub Pages playground (`docs/index.html`, `docs/playground.js`) workbench
  redesign, URL `?preset=` deep links, four additional real-backend presets
  (Slack HTTP 200 `ok: false`, GraphQL HTTP 200 errors, DynamoDB empty `Query`,
  Redis `nil`), JSON-LD metadata, static crawlable documentation covering all
  20 fixtures and 12 reason codes, `docs/.nojekyll`, `docs/sitemap.xml`,
  `docs/llms.txt`, and `docs/logo-80.png` / `docs/logo-112.png` navbar assets.
- Discovery manifests `skills.sh.json` and `context7.json`, plus
  `.github/dependabot.yml` for GitHub Actions and `pip` dependency updates.

### Changed

- Updated `README.md` with a top-of-page before/after failure trace, 30-second
  quickstart, `resultseal init`, `@seal_tool` / `seal_mcp_result`, and
  `replay --format junit|sarif` documentation alongside the comparison table
  and 20-fixture count.
- Updated Claude Code and Codex plugin manifests to `0.4.0`, hook `uv`
  requirement to `resultseal>=0.4,<1`, and `SKILL.md` to highlight
  `resultseal init` templates and sample inference.
- Updated `pyproject.toml` summary, Trove classifiers, and `Security` URL.

## [0.3.0] — 2026-11-23

### Added

- A Claude Code and Codex plugin under `plugins/resultseal`, installable from
  this repository's marketplaces. Its `PostToolUse` hook checks MCP tool
  results against `.resultseal/contracts/<tool_name>.json` and blocks those
  that do not seal; its skill writes and explains those contracts. A
  contract used only by the hook may omit `source_ref` and `target_ref`.
  With [uv](https://docs.astral.sh/uv/) on `PATH`, the hook fetches the
  newest compatible `resultseal` from PyPI itself, so installing the plugin
  is enough. A hook that cannot run its check blocks the result.
- The issue chooser links GitHub Discussions for questions and the
  playground for trying a contract before filing a bug.

### Changed

- `SECURITY.md` points to GitHub private vulnerability reporting.
- The roadmap lists the agent plugin as shipped and states that the planned
  plugin API is for adapters. Contributing guidelines point to the plugin.
- Package keywords include `claude-code`, `codex` and `mcp-hooks`.
- Issue templates use absolute links.

### Removed

- Internal launch and discovery planning documents under `docs/community/`.
- Unused copies of the logo SVG under `docs/` and an offline-only
  clean-install script that CI never ran.

## [0.2.1] — 2026-11-09

### Fixed

- Nested JSON strings in JSON/HTTP bodies and stdio output now enforce depth
  and node limits, including decoder recursion errors. Non-finite numbers
  cannot seal through nested JSON parsing (D28).
- MCP results missing top-level `outputSchema.required` fields now block as
  partial, including non-object structured content (D28).
- Explicit null timestamps are rejected instead of replaced with the current
  clock, and contracts loaded from mappings respect input limits (D28).
- The browser playground follows these checks with parity regression cases.
- Source archives exclude local agent configurations and instructions.
- Unpaired Unicode surrogates are rejected in strings and object keys before
  promotion. UTF-8 encoding and JSON decoder integer-limit failures now return
  stable ResultSeal errors instead of Python tracebacks.

### Changed

- Development checks use the selected Python interpreter; build failures
  propagate without falling back to a different build tool.
- README describes validation scope and installation context more precisely.
- Pages adds search and social metadata; community guidance includes a
  discovery plan and removes unsuitable listing and launch advice.

## [0.2.0] — 2026-10-15

### Added

- Public Python API at the package root: `resultseal.check()` returns a
  `CheckResult` (decision, truth state, reason codes, envelope, payload);
  `resultseal.seal()` returns the verified payload or raises
  `BlockedObservation`; `resultseal.load_contract()` accepts a path or a
  mapping. `CheckResult.record()` is byte-identical to
  `resultseal check --format json` (D26).
- Framework examples for smolagents (#19) and AutoGen (#13), both run end to
  end against the real frameworks.
- Fixtures for a DynamoDB empty `Query` (#24) and Elasticsearch zero hits
  (#23, PR #25).
- The wheel ships a `py.typed` marker.
- Python 3.14 support.

### Fixed

- **Stale observations could seal.** An unquoted YAML `observed_at` loads as
  a `datetime`; the adapter discarded it and substituted the reference
  clock, so arbitrarily old evidence passed `max_age_seconds` freshness. The
  clock is now used only when `observed_at` is absent (D25).
- `resultseal replay` reported a correctly rejected fixture as a failure
  (exit 3) and stopped, so `resultseal replay fixtures/*.yaml` never reached
  the fixtures after `unsafe-input.yaml`. Rejections that match their
  expected codes now print `MATCH` and the run continues (D27).
- Inputs that crashed with a traceback instead of a stable error code:
  construct-time YAML errors (`AttributeError` from a misnamed exception
  class), tagged scalars that do not parse under their tag (`!!int abc`),
  JSON nesting deep enough to exhaust the decoder's recursion limit, and a
  non-string `kind`.
- Deeply nested flow YAML took ~28 s to reject because PyYAML's scanner is
  quadratic in nesting depth; the depth bound is now enforced while
  scanning, before parsing, and fails in milliseconds.
- YAML timestamps inside payloads crashed content hashing; they now
  canonicalize as ISO-8601 (PR #26).
- Malformed contract field types now consistently raise `CONTRACT_INVALID`
  (PR #26).
- The GitHub Pages playground disagreed with the engine: its "Complete MCP
  result" preset would be blocked by ResultSeal, and one preset contract was
  invalid. The playground now runs a port of the engine that CI checks
  against the package on every fixture and preset.

### Changed

- Framework examples delegate to `resultseal.seal` and load their contract
  once, instead of re-implementing the pipeline per call.
- The package version is single-sourced in `src/resultseal/_version.py`.
- Development status is now Beta.
- README rewritten around the public API; its Python examples are executed
  by the test suite. The fixture catalog now lists every shipped fixture.

## [0.1.3] — 2026-09-12

### Added

- HTTP 404 structured-error fixture (`fixtures/http-404-structured-error.yaml`)
  proving that error response bodies cannot be promoted to domain `not_found`
  claims; transport failures block with `unknown` / `TRANSPORT_FAILED` (#18, PR #22).
- GraphQL HTTP 200 partial-error fixture (`fixtures/graphql-error-200.yaml`)
  demonstrating fail-closed `partial` evaluation (`MISSING_REQUIRED_FIELD`) for
  non-empty response envelopes carrying `data: null` and errors (#8, PR #16).
- Redis GET key-miss nil response fixture (`fixtures/redis-nil-response.yaml`)
  demonstrating `empty` classification on cache misses (#12, PR #14).
- Agent framework tool guard examples: LangGraph (`examples/langgraph_tool_guard.py`),
  CrewAI (`examples/crewai_tool_guard.py`), LlamaIndex (`examples/llamaindex_tool_guard.py`),
  and LangChain (`examples/langchain_tool_guard.py`).
- High-resolution transparent vector brand assets and GitHub Pages playground.

## [0.1.2] — 2026-09-03

### Added

- Interactive CLI verdict coloring (`feat(cli): color interactive verdicts`):
  highlights `sealed` / `MATCH` in green and `blocked` / `MISMATCH` in red on
  interactive terminals (`sys.stdout.isatty()`). Respects `NO_COLOR` and leaves
  JSON output byte-deterministic (#4, PR #6).
- Offline Pydantic-AI agent tool result guard example (`examples/pydantic_ai_guard.py`)
  demonstrating observation integrity validation before returning tool results to
  the agent loop (#3, PR #5).
- SQL empty-result fixture (`fixtures/sql-empty-query.yaml`) demonstrating that database
  query empty results fail-closed as `EMPTY_WITHOUT_NOT_FOUND_SENTINEL` (#2).
- Hardened core invariants (D23): fail-closed NOT_FOUND claim checks, DISPATCHED
  transport state checking, MappingProxyType immutable metadata, future timestamp
  rejection, and float -0.0 canonical JSON normalization.
- Three fixtures from production LinkedIn automation integration (D22):
  `bare-json-payload.yaml`, `empty-body-effect.yaml`, and
  `effect-with-recorded-facts.yaml`.

## 0.1.1 — 2026-08-23

### Fixed

- Shipped examples now work end to end: `examples/http_empty.json` carries
  its body under the field name the HTTP adapter actually hashes (`body`,
  previously the unread `response_body`, so the envelope hashed null);
  `examples/mcp_result.json` gained the `source_ref`/`target_ref` identity
  fields every adapter input requires; and new
  `examples/customer_contract.json` makes both runnable through
  `resultseal check`. Example validation no longer skips raw-response
  shapes — each must normalize into an envelope satisfying
  `schemas/observation-envelope.v1.json` (D21).

### Added

- Tag-driven publish workflow: a `v*` tag runs the full gate suite,
  builds and smoke-installs the wheel, then uploads to PyPI via trusted
  publishing and attaches artifacts to a GitHub Release.
- A naive-but-parseable `observed_at` under `max_age_seconds` freshness
  now blocks as `unknown`/`SCHEMA_INVALID` instead of escaping `evaluate`
  as an unclassified `TypeError` (D18).
- `resultseal replay --format json --redact` now redacts before
  fingerprinting, matching `resultseal check`, so the printed
  `deterministic_fingerprint` verifies against the printed record.
  Redacted replay output differs byte-wise from 0.1.0; unredacted output
  is unchanged (D19).

### Changed

- Internal readability cleanups with no behavior change: shared
  expectation-matching and record-pipeline helpers, single homes for
  `format_clock` and the fingerprint key, unused parameters removed (D20).

## 0.1.0 — 2026-08-22 (public alpha)

First implementation release. Offline, deterministic observation-integrity
gate for AI-agent tool results.

### Added

- Typed, frozen observation envelope and contract models with strict
  construction (`models.py`); stable error taxonomy mapping failures to
  public reason codes and CLI exit codes (`errors.py`).
- Canonical JSON serialization, `content_hash`, and self-excluding decision
  fingerprints (`canonical.py`).
- Pure promotion rules engine with documented precedence, natural-order
  source-version comparison, and injected clock (`rules.py`).
- Bounded safe input loading: size/depth/node/string limits before parse;
  YAML restricted to an explicit tag allowlist with anchors/aliases rejected;
  path containment helpers (`limits.py`, `safeio.py`).
- Contract and self-contained fixture loaders (`contracts.py`,
  `fixtures.py`); shipped fixtures embed their contracts inline.
- HTTP/JSON, MCP-style, and stdio normalizers establishing structural facts
  only (`normalize.py`).
- CLI: `resultseal version | validate | check | replay` with stable exit
  codes (0/1/2/3) and deterministic JSON or Markdown reports (`cli.py`,
  `report.py`).
- Reason-code `PROTOCOL_CONFLICT` for self-contradicting protocol results
  (e.g. MCP `isError: true` alongside success-shaped content), added per the
  ERROR_CODES extension process.
- Contract schema v1 gains optional `min_source_version` (additive D8).

### Guarantee scope

Deterministic given identical inputs and a pinned reference clock. Reports
and fingerprints never contain wall-clock values. Max-age freshness uses the
injected clock only. See docs/specs/THREAT_MODEL.md for the security boundary: this
tool protects the local promotion decision, not external systems.
