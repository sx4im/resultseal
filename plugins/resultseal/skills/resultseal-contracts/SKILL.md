---
name: resultseal-contracts
description: Write, validate and debug ResultSeal contracts for MCP PostToolUse hooks. Use when an agent infers facts from empty or partial results, unexpected status values or unverified task completion, or when explaining a blocked result.
---

# ResultSeal contracts for MCP tools

Install `resultseal>=0.6.1,<1` before enabling this plugin. After an MCP tool call,
the hook checks the first matching contract in `.resultseal/contracts/`
with extension `.json`, `.yaml` or `.yml`. A well-formed event within the
1 MiB limit passes through if the tool has no contract. A block replaces
the result in Codex and adds a warning beside the original result in
Claude Code. A block cannot undo a tool's effects.

## Add a contract for a tool

1. Find the exact tool name. MCP tools are named `mcp__<server>__<tool>`, for
   example `mcp__crm__get_customer`. The file name must match it exactly.
2. Use `resultseal init` to generate a v1 contract from a starter template
   or a known good response.

```bash
# List built-in starter templates (github-issue, github-pr, postgres-query, http-json, not-found)
resultseal init --list-templates

# Start from a built-in template
resultseal init --template github-issue --tool mcp__github__get_issue

# Or infer required_fields from one or more real non-empty tool responses (JSON, YAML, or stdin '-')
resultseal init sample.json --tool mcp__crm__get_customer
```

   Use `--stdout` to preview the contract or `--out PATH` for a different
   location. The CLI rejects empty samples and protocol errors and refuses
   to overwrite existing files without `--force`.

3. Review `.resultseal/contracts/<tool_name>.json`. Samples can suggest
   common keys. Choose the values that matter from the service's documented
   behavior. For example, this CRM returns `ok: true` on success and the
   answer needs a populated ID and name.

```json
{
  "schema_version": "1",
  "claim_type": "found",
  "required_fields": [],
  "non_empty_fields": ["customer_id", "name"],
  "required_values": {"ok": true},
  "freshness": {"mode": "not_required"},
  "source_ref": "mcp://crm",
  "target_ref": "crm:customer"
}
```

4. Run `resultseal validate .resultseal/contracts/mcp__crm__get_customer.json`
   with the actual file name. Confirm the output includes `valid (contract)`.
   Try a known success and a partial response with `resultseal check`.
   For the example above, keep the ID and name populated and change `ok`
   to `false`. Expect `REQUIRED_VALUE_MISMATCH`.

## Choosing fields

- Use `found` or `read_complete` for lookups and reads. Use
  `not_found` only when the server returns an explicit absence value, and set
  `not_found_sentinel` to that value (for example `"NOT_FOUND"`). An empty
  list or object never proves absence. Required fields still apply.
- `required_fields` checks top-level key presence. A present null passes
  this check. Both options below require their keys to exist, so those
  keys can be omitted from `required_fields`.
- `non_empty_fields` rejects null, blank text, `[]` and `{}`. Zero and
  `false` count as populated. Validate nested contents separately.
- `required_values` compares exact booleans or nonblank strings. Use
  `"required_values": {"has_more": false}` to reject a page with more results.
  The last page alone cannot prove the caller read earlier pages.
  For a different expected ID on each call, check it against the input
  in application code. The hook applies one fixed contract per tool.
- Set `freshness` to `{"mode": "not_required"}` unless the host supplies
  trustworthy timestamps or versions. A missing timestamp defaults to the
  check time and cannot reveal stale cached data.
- Use the Python API for `effect_observed` and `task_complete`. Both require
  evidence even if the contract omits `effect_evidence_required`. Setting it
  to `false` invalidates the contract. A matching `status` or a tool's own
  `evidence_refs` cannot verify an outcome. Independently confirm it, then
  pass verified references in the `evidence_refs` argument to `check_mcp_result`.
- Include `source_ref` and `target_ref` for CLI validation. The hook checks
  reported references when present on a result mapping. Missing values
  default to contract labels and cannot independently confirm identity.

## When a result is blocked

The hook reports the truth state and reason codes. Do not state the blocked
result as fact. Explain the code and what remains unknown. Check for side
effects before considering a retry.

| Reason code | Meaning |
|---|---|
| `EMPTY_WITHOUT_NOT_FOUND_SENTINEL` | The result is empty or lacks the required absence sentinel. |
| `PROTOCOL_CONFLICT` | The tool set `isError: true` or returned a result type other than `complete`. |
| `MISSING_REQUIRED_FIELD` | A key named by a field check or output schema is missing. |
| `EMPTY_REQUIRED_FIELD` | A key in `non_empty_fields` has an empty value. |
| `REQUIRED_VALUE_MISMATCH` | A value differs in type or value from `required_values`. |
| `SCHEMA_INVALID` | A field has the wrong shape, such as a text block with null text. |
| `PARSE_FAILED` | Check the event, response or contract for invalid JSON or duplicate keys. |
| `LIMIT_EXCEEDED` | Check document and field limits and the 1 MiB UTF-8 limit for the complete event. |
| `UNVERIFIED_EFFECT` | The hook has no independent evidence of a write or completion. |

When the hook cannot read the host event or identify a unique tool name,
it can block before looking up a contract. In that case the error event on
standard error shows `tool_name` and `resultseal_version` as `"unknown"`
and `contract` as `null`.

See the [reason codes](https://github.com/sx4im/resultseal/blob/master/docs/specs/ERROR_CODES.md)
and [promotion rules](https://github.com/sx4im/resultseal/blob/master/docs/specs/PROMOTION_RULES.md).
