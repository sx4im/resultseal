# Adapter and Normalization Contracts

Adapters translate external result shapes into the common envelope. They do not decide truth merely from a protocol-level success.

## HTTP/JSON adapter

Input fields may include status code, headers, body, request target, response target, parsed JSON, and observed timestamp. HTTP 2xx and 3xx responses may establish `transported` but never automatically establish `complete`, `not_found`, or `sealed`.

## MCP-style adapter

Recognize `structuredContent`, text content, `outputSchema`, and `isError`.
Text content may arrive as a flat `text` string or, as in a standard MCP
`CallToolResult`, in a `content` array. When `text` is absent and `content` is
a list, the `text` of every block whose `type` is `"text"` is joined with
`"\n"` and used as the payload and hashed content, exactly like a flat `text`.
Other block types (image, audio, resource) are ignored, and a `content` array
with no text block is empty. A flat `text` key, when present, wins and
`content` is ignored.
Check top-level fields listed in `outputSchema.required`; missing fields block
at the completeness step as `partial` / `MISSING_REQUIRED_FIELD`, even if the
contract's own `required_fields` list is empty. This adapter does not implement
full JSON Schema validation (types, nested schemas or constraints). Preserve the
distinction between structure and meaning. An empty structured object is not
automatically not-found. An `isError` conflict produces a safe blocking state.

## Stdio/CLI adapter

Capture exit code, stdout, stderr, command identity, and optional machine-readable output. A zero exit code establishes transport/process completion only. Missing stdout or an absent required field must remain `empty`, `partial`, or `unknown` according to the contract.

## JSON adapter

A `kind: json` input must carry its payload under `body`, exactly like the
HTTP adapter. Top-level input fields other than `body` are observation
metadata, never the payload — an input with identity fields but no `body`
is an *empty* observation and blocks as `EMPTY_WITHOUT_NOT_FOUND_SENTINEL`
(see `fixtures/bare-json-payload.yaml`). This is the most common
integration mistake: passing the payload object itself as the whole input.

## Adapter invariants

Adapters must be deterministic, bounded, redaction-aware, and side-effect-free. They must not execute returned strings, follow URLs, load imports, invoke shells, or send data outside the process.

`observed_at` defaults to the injected reference clock only when the input
omits it. A present value is kept: strings verbatim, unquoted YAML
timestamps as ISO-8601, anything else is `SCHEMA_INVALID`. Substituting the
clock for a present timestamp would make old evidence look fresh (D25).
An explicit null is invalid; it does not count as an omitted timestamp.

Nested JSON strings in `body` or JSON-formatted `stdout` use the safe JSON
loader under default limits, as nested YAML already does. Bounds for the outer
document can be customized through the Python API; nested document bounds
remain the package defaults. NaN/Infinity constants are invalid JSON, and
non-finite parsed numbers are rejected before evaluation.
Strings and object keys must encode as UTF-8; unpaired Unicode surrogates are
`SCHEMA_INVALID`. JSON decoder failures, including integer-conversion limits,
are `PARSE_FAILED`. ResultSeal leaves the interpreter's numeric limits in place.

## Body-less success protocols (effect claims)

Some protocols report success with an empty body — an HTTP 204 DELETE is
the canonical case. An empty observation can never support a claim, so an
adapter that passes the emptiness through will always block as `EMPTY_WITHOUT_NOT_FOUND_SENTINEL` (`fixtures/empty-body-effect.yaml`). The
correct pattern is to record the structural fact the exchange *did*
produce — the HTTP status — as the payload, and reference it in
`evidence_refs`; an `effect_observed` contract then seals on real
evidence (`fixtures/effect-with-recorded-facts.yaml`). Never fabricate
semantics; record facts.

