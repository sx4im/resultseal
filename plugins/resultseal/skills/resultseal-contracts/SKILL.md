---
name: resultseal-contracts
description: Write, validate and debug ResultSeal contracts for MCP PostToolUse hooks. Use when an agent infers facts from empty results, MCP error responses or missing required fields, or when explaining why ResultSeal blocked a result.
---

# ResultSeal contracts for MCP tools

The hook runs after an MCP tool call and checks the first matching contract
in `.resultseal/contracts/` with extension `.json`, `.yaml` or `.yml`.
Tools without a contract pass through. A block replaces the result in Codex
and adds a warning beside the original result in Claude Code. A block cannot
undo a tool's effects.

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

3. Review `.resultseal/contracts/<tool_name>.json` and require only the
   top-level fields the answer depends on. For example, a customer lookup
   might require both an ID and a name.

```json
{
  "schema_version": "1",
  "claim_type": "found",
  "required_fields": ["customer_id", "name"],
  "freshness": {"mode": "not_required"},
  "source_ref": "mcp://crm",
  "target_ref": "crm:customer"
}
```

4. Run `resultseal validate .resultseal/contracts/mcp__crm__get_customer.json`
   with the actual file name. Confirm the output includes `valid (contract)`.

## Choosing fields

- Use `found` or `read_complete` for lookups and reads. Use
  `not_found` only when the server returns an explicit absence value, and set
  `not_found_sentinel` to that value (for example `"NOT_FOUND"`). An empty
  list or object never proves absence. Required fields still apply.
- `required_fields` checks for key presence. A service-specific error such
  as `{"ok": false}` can pass a contract that only requires the key `ok`.
  Require fields specific to a successful result.
- Set `freshness` to `{"mode": "not_required"}` unless the host supplies
  trustworthy timestamps or versions. A missing timestamp defaults to the
  check time and cannot reveal stale cached data.
- Use the Python API for effect claims. The hook supplies no evidence references.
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
| `PROTOCOL_CONFLICT` | The tool set `isError: true`. |
| `MISSING_REQUIRED_FIELD` | A contract or output schema field is missing. |
| `PARSE_FAILED` | The result or contract could not be parsed. |
| `UNVERIFIED_EFFECT` | An effect claim without evidence references. |

See the [reason codes](https://github.com/sx4im/resultseal/blob/master/docs/specs/ERROR_CODES.md)
and [promotion rules](https://github.com/sx4im/resultseal/blob/master/docs/specs/PROMOTION_RULES.md).
