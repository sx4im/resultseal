# Adapter inputs

Use `resultseal.check(raw, contract)` with a mapping that describes the tool
response. Include `source_ref` and `target_ref` from the actual call. Prefer
an explicit `kind`. Without one, ResultSeal checks for MCP fields
(`structuredContent`, `isError`, `outputSchema`, `resultType` or a result containing only
typed content blocks and recognized metadata), then command fields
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

### Large JSON bodies in Python

A string passed directly in `body` counts as one field. The default limit
is 16,384 characters. If your HTTP client returns a larger serialized object
or array, pass the text or bytes to `resultseal.parse_json_body` first.
It accepts up to 131,072 bytes by default and applies the string limit to
each decoded key and value.

```python
import json
import resultseal

contract = resultseal.load_contract({
    "schema_version": "1",
    "claim_type": "found",
    "required_fields": ["customer_id", "name"],
    "freshness": {"mode": "not_required"},
    "source_ref": "crm://customers",
    "target_ref": "customer:42",
})
history = [{"id": str(i), "note": "x" * 200} for i in range(90)]
text = json.dumps({"customer_id": "42", "name": "Ada", "history": history})
response = {
    "kind": "http_json",
    "status_code": 200,
    "source_ref": "crm://customers",
    "target_ref": "customer:42",
    "body": resultseal.parse_json_body(text),
}
print(resultseal.check(response, contract).decision)  # sealed
```

The helper rejects scalars, malformed JSON, duplicate keys and oversized
documents with a `ResultSealError`. Parsing alone makes no decision.
`check` still applies limits to the complete response and evaluates the
contract. To use custom bounds, pass the same `limits=` argument to both
calls. In CLI and playground input, supply the object or array directly.

## MCP

Set `kind: mcp` for flat text, snake_case fields or ambiguous content.
A supplied `isError` or `is_error` must be boolean. A true flag blocks
promotion even when the payload resembles a success. Use only one spelling
of each structured content or output schema field.

The [MCP result type](https://modelcontextprotocol.io/specification/2026-07-28/schema#calltoolresult)
must be a string when present. An omitted type defaults to `"complete"`
for older servers. If either `resultType` or `result_type` holds a string
other than `"complete"`, ResultSeal blocks with `PROTOCOL_CONFLICT` and
truth state `unknown`. For example,
[`"input_required"`](https://modelcontextprotocol.io/specification/2026-07-28/server/tools#input-required-tool-results)
means the tool call still needs input before it can finish.

If supplied, `content` must be an array of blocks. Each block needs a
nonblank string `type`. A `text` block also needs a string `text` field.
These checks apply even when structured data or flat text takes precedence.
Use the top-level `text` field for a single string.

The adapter prefers non-null `structuredContent`. Otherwise it uses `text`
if present, or joins text blocks from `content` with newlines. Image, audio
and resource blocks contribute no text. For a successful result, a leading
`{` or `[` after whitespace signals a serialized JSON object or array.
The CLI, Python helpers and playground decode it before checking fields.
Malformed JSON and duplicate keys raise `PARSE_FAILED`. Other text remains
a string. The adapter skips decoding text for failed or unfinished calls.

An optional `outputSchema` must be an object. Its `required` array lists
top-level keys to check on the selected payload. ResultSeal checks only
this subset of the [MCP output schema](https://modelcontextprotocol.io/specification/2026-07-28/server/tools).
Use a schema validator for nested constraints and types.

The Python helpers `check_mcp_result` and `seal_mcp_result` also handle
SDK-like results and lists or tuples of blocks. They preserve `source_ref`,
`target_ref`, `observed_at` and `source_version` from a mapping or SDK object.
An SDK attribute set to `None` counts as absent. Explicit nulls in mappings
go through normal validation. Source or target arguments that contradict
the result raise an error. Missing references default to contract labels,
so pass actual identifiers when identity matters.
Some SDKs coerce values or discard extra fields. Check the original mapping
when exact wire types or response metadata matter.

Before joining text, the Python helpers accept up to 4,096 blocks and
131,072 UTF-8 bytes of block text, including the inserted newlines.
They reject oversized results without truncating them.
When a server also provides structured content, the helpers validate the
blocks and pass only the selected payload to the rules. A serialized copy
of a large structured result does not count as an extra payload field.

For a write, pass `evidence_refs` as a keyword argument to
`check_mcp_result`, `seal_mcp_result` or `mcp_adapter_input` only after
your application independently verifies the outcome. These helpers ignore
references returned by the tool. With raw `check`, construct the envelope
yourself and set `evidence_refs` on that envelope. Never pass an untrusted
response through as the entire envelope.

When upgrading from 0.5.1, replay existing MCP text samples. For serialized
objects and arrays, the raw adapter now hashes the decoded value. Derived
observation and tool-call IDs can change.

## Command output, YAML and claims

| Kind | Input and behavior |
|---|---|
| `stdio` | Provide an integer `exit_code` and `stdout`. A nonzero code blocks. At zero, use `output_format: json` to parse JSON text. A message in `stderr` cannot substitute for missing stdout. |
| `yaml` | Supply a string in `value`. The restricted YAML loader rejects aliases, anchors and unsupported tags before evaluation. |
| `claim_only` | A `claim` without a tool observation always blocks with `NO_DISPATCH`. |

## Shared fields and limits

Supply `observed_at` with a time zone for cached data. Only an omitted value
defaults to the injected clock. An explicit null fails validation. YAML
dates and timestamps in returned payloads become ISO 8601 strings after
evaluation. Quote a date if it must match a string sentinel. An age policy
blocks a timestamp without an offset. Version policies read `source_version`.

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
