# ResultSeal plugin for Claude Code and Codex

An empty customer lookup does not prove that a customer is absent. ResultSeal
checks MCP results against a contract you choose for each tool. The plugin
includes a `PostToolUse` hook and a `resultseal-contracts` skill for writing
contracts and explaining blocked results.

**A block changes what the agent sees after a tool runs.** Codex replaces
the result with the reason. Claude Code shows the reason alongside the
original result. The hook cannot prevent a tool call, undo its effects or
guarantee the agent's answer. Once the hook can identify the tool, it checks
the response only if that tool has a contract.

## Install

The host must be able to run `python3` from its `PATH`. Use Python 3.11 or
later. The 0.6.1 plugin requires a stable ResultSeal release from 0.6.1
up to but excluding 1.0. Upgrade the package before updating the plugin.
Start your agent from the environment where you installed the package.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --upgrade 'resultseal>=0.6.1,<1'
```

Before enabling the hook, run `python3 --version` and
`python3 -m resultseal version` in the shell that launches the host.
On Windows a virtual environment may provide only `python.exe`. If the
host cannot find `python3`, the hook cannot start or run its fallback.

For a checkout ahead of PyPI, run `python3 -m pip install -e .` at the
repository root to install the matching code. If the hook finds an older
package, it blocks guarded results with an upgrade instruction. Restart
the host after updating the package.

If `python3` cannot import the package, the hook looks for a `resultseal`
command on `PATH` with a direct Python interpreter path in its first line.
This includes typical `pipx` and `uv tool` installations. Otherwise, if
[uv](https://docs.astral.sh/uv/) is on `PATH`, the hook runs
`uv run --with 'resultseal>=0.6.1,<1'`, which can download packages from
PyPI. Install the package in the hook's Python environment for offline use.

### Claude Code

```bash
claude plugin marketplace add sx4im/resultseal
claude plugin install resultseal@resultseal
```

### Codex

```bash
codex plugin marketplace add sx4im/resultseal
codex plugin add resultseal@resultseal
```

Open `/hooks` in Codex and review the ResultSeal hook. Codex skips new or
changed hooks until you trust them.

## Guard a tool

Suppose your CRM returns `ok: true` on success and you need both a customer
ID and a name. Save this contract as
`.resultseal/contracts/mcp__crm__get_customer.json` in your project. Match
the file name to the tool name shown by your host. The hook looks for
`.json`, `.yaml`, then `.yml` in that order.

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

To check the contract and try a response locally, run these commands from
the project directory.

```bash
resultseal validate .resultseal/contracts/mcp__crm__get_customer.json
echo '{"kind":"mcp","source_ref":"mcp://crm","target_ref":"crm:customer","structuredContent":{}}' |
  resultseal check - --contract .resultseal/contracts/mcp__crm__get_customer.json
```

Validation prints `valid (contract)`. The empty response exits with code
`1` and reason `EMPTY_WITHOUT_NOT_FOUND_SENTINEL`. A guarded MCP call with
the same empty result produces a block message containing that reason.

| Result under this contract | Outcome |
|---|---|
| Empty content, `[]`, `{}` or an empty string | `EMPTY_WITHOUT_NOT_FOUND_SENTINEL` |
| `isError: true` | `PROTOCOL_CONFLICT` |
| `resultType: input_required` or another type other than `complete` | `PROTOCOL_CONFLICT` |
| Object missing `name`, `customer_id` or `ok` | `MISSING_REQUIRED_FIELD` |
| `{"customer_id": "42", "name": " ", "ok": true}` | `EMPTY_REQUIRED_FIELD` |
| `{"customer_id": "42", "name": "Ada", "ok": false}` | `REQUIRED_VALUE_MISMATCH` |
| `{"customer_id": "42", "name": "Ada", "ok": true}` | Passes through unchanged |

`required_fields` checks only for top-level key presence. The two optional
checks also require their keys to exist, so listing them again is unnecessary.
`non_empty_fields` rejects null, blank text, `[]` and `{}`. Zero and `false`
count as populated. `required_values` checks exact booleans or nonblank
strings. For example, neither `1` nor `"true"` matches `true`.

The hook applies one fixed contract per tool. When the expected ID changes
on each call, compare the returned ID with the requested ID in application
code. You can also build a per-call contract in Python with the expected
string ID in `required_values`.

For an absence claim, use a separate `not_found` contract with a documented
`not_found_sentinel`. Each field check still applies to the absence response.

## What the hook can verify

The complete host event must fit in 1 MiB (1,048,576 UTF-8 bytes), including
metadata. A larger event blocks with `LIMIT_EXCEEDED`. Invalid JSON,
including `NaN`, or duplicate routing keys such as `tool_name` cause
`PARSE_FAILED` before contract lookup.
Once the hook identifies a tool without a contract, the response passes
through unchecked.

For a guarded tool, duplicate JSON keys in the response block with
`PARSE_FAILED`. When reading content blocks, the hook rejects a null `text`
value with `SCHEMA_INVALID` even if another block contains valid text. The
[document and field limits](../../docs/specs/THREAT_MODEL.md) still apply.

The hook evaluates what the host supplies in `tool_response`. It accepts
MCP result objects, content blocks and strings. A flat `text` field takes
precedence over content blocks. For a successful response without
`structuredContent`, text starting with `{` or `[` must be valid JSON.
The MCP helper also checks top-level fields listed in `outputSchema.required`.

Standard MCP results often lack an observed source, target, timestamp and
version. The helper preserves these fields when present on a result mapping.
Otherwise, the source and target default to the contract's labels, and the
observation time defaults to the time of the check. Those defaults cannot
establish the real source, customer identity or age of cached data. The hook
uses the tool name for any reference omitted from the contract. Include
both references for `resultseal validate`.

Use `freshness.mode` of `not_required` unless the tool supplies reliable
metadata. For independent identity or freshness checks, pass observed
metadata to `resultseal.seal` in your own code.

Use the hook for `found`, `read_complete` and `not_found`. It cannot verify
a write or task completion. Even a matching `"status": "done"` with
tool-supplied `evidence_refs` leaves a `task_complete` claim blocked with
`UNVERIFIED_EFFECT`. Both `task_complete` and `effect_observed` require
evidence by default, and setting `effect_evidence_required` to `false`
invalidates the contract. In your application, independently verify the
outcome and pass those references as the `evidence_refs` keyword argument to
[`resultseal.check_mcp_result`](../../docs/specs/ADAPTERS.md#mcp).

For a guarded tool, an invalid contract or a package loading failure produces
a block with an explanation. The hook writes the block as UTF-8 JSON to
standard output and one UTF-8 JSON decision or error event to standard error.
If a delegated check returns invalid UTF-8, the hook blocks with
`HOOK_DELEGATION_FAILED`. A sealed result produces no hook output.

## Updates

To update the plugin manually, run the commands for your host and restart
the session.

```bash
claude plugin marketplace update resultseal && claude plugin update resultseal@resultseal
codex plugin marketplace upgrade resultseal && codex plugin add resultseal@resultseal
```

Update the Python package separately in the environment used by the hook.
