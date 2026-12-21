# Adapter inputs

Use `resultseal.check(raw, contract)` with a mapping that describes the tool
response. Include `source_ref` and `target_ref` from the actual call. Prefer
an explicit `kind`. Without one, ResultSeal checks for MCP fields
(`structuredContent`, `isError` or `outputSchema`), then command fields
(`exit_code`, `stdout` or `stderr`), then `status_code`, and defaults to JSON.

## JSON and HTTP

This response works with the [customer contract](CONFIG_CONTRACT.md).

```json
{
  "kind": "http_json",
  "status_code": 200,
  "source_ref": "crm://customers",
  "target_ref": "customer:42",
  "body": {"customer_id": "42", "name": "Ada"}
}
```

For both `json` and `http_json`, put the payload in `body`. A missing body
is empty. A nonempty string in `body` is parsed as JSON. Pass structured
values directly when possible. See [a misplaced payload](../../fixtures/bare-json-payload.yaml).

For HTTP, `status_code` must be an integer. Only 200–399 proceeds to body
parsing. An HTTP 404 blocks as `TRANSPORT_FAILED`, even if the body describes
a missing record. HTTP 200 with a nonempty error object needs a contract
that requires fields specific to success. The adapter uses `response_target`,
then `target_ref`, then `request_target`. Conflicting `response_target` and
`target_ref` values cause a schema error. An explicit `target_ref` passed
to `@seal_tool` must agree with the resolved HTTP target.
The contract's target serves as a fallback only when the tool and decorator
both omit the target.

## MCP

Use `kind: mcp` for a result containing only `content` or `text`. A supplied
`isError` must be boolean. A true flag blocks promotion even when the
payload resembles a success.

The raw adapter prefers non-null `structuredContent`. Otherwise it uses
`text` if present, or joins text blocks from `content` with newlines.
Image, audio and resource blocks contribute no text. The raw adapter keeps
text as text. An optional `outputSchema` must be an object. Its `required`
array lists top-level keys to check in structured content. ResultSeal checks
only this subset of the [MCP output schema](https://modelcontextprotocol.io/specification/2026-07-28/server/tools).
Use a schema validator for nested constraints and types.

The Python helpers `check_mcp_result` and `seal_mcp_result` also handle
SDK-like results and sequences of blocks. On a successful text response
beginning with `{` or `[` after leading whitespace, they require valid
bounded JSON and use the parsed object or array. They preserve source,
target, timestamp and version supplied in a mapping. Explicit source or
target arguments that contradict the mapping raise an error. Missing
references default to contract labels, so pass actual identifiers when
identity matters.

## Command output, YAML and claims

| Kind | Input and behavior |
|---|---|
| `stdio` | Provide an integer `exit_code` and `stdout`. A nonzero code blocks. At zero, use `output_format: json` to parse JSON text. A message in `stderr` cannot substitute for missing stdout. |
| `yaml` | Supply a string in `value`. The restricted YAML loader rejects aliases, anchors and unsupported tags before evaluation. |
| `claim_only` | A `claim` without a tool observation always blocks with `NO_DISPATCH`. |

## Shared fields and limits

Supply `observed_at` with a time zone for cached data. Only an omitted value
defaults to the injected clock. An explicit null fails validation. YAML
dates and timestamps become ISO 8601 strings. An age policy blocks a
timestamp without an offset. Version policies read `source_version`.

When omitted, `observation_id` and `tool_call_id` derive from a hash of the
adapter's content. Use explicit IDs to distinguish identical calls. Use
`evidence_refs` to record references your integration has verified.

Nested JSON and YAML documents use [default limits](THREAT_MODEL.md) even
if a Python caller changes the outer limits. The browser playground handles
JSON. Use the CLI for YAML and fingerprinted records.

## Empty responses to writes

An [HTTP 204 with no body](../../fixtures/empty-body-effect.yaml) cannot
support an effect claim by itself. If your integration records a status and
a verified receipt, it can provide those [recorded facts](../../fixtures/effect-with-recorded-facts.yaml)
as the payload and evidence. Limit the claim to what those facts establish.
An accepted request can still be awaiting completion.
