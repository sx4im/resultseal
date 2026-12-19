# ResultSeal plugin for Claude Code and Codex

An empty customer lookup does not prove that a customer is absent. ResultSeal
checks MCP results against a contract you choose for each tool. The plugin
includes a `PostToolUse` hook and a `resultseal-contracts` skill for writing
contracts and explaining blocked results.

**A block changes what the agent sees after a tool runs.** Codex replaces
the result with the reason. Claude Code shows the reason alongside the
original result. The hook cannot prevent a tool call, undo its effects or
guarantee the agent's answer. Tools without a contract pass through.

## Install

The hook runs `python3` and requires Python 3.11 or later. For a local
installation, activate a virtual environment, install the package and
start your agent from that environment.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --upgrade 'resultseal>=0.5,<1'
```

When testing a checkout, use `python3 -m pip install -e .` at the repository
root to run the same code as the checkout. The 0.5 plugin requires a 0.5 or newer
0.x release of the Python package. If it finds 0.4.0 it blocks guarded calls
with an upgrade instruction. Restart the host after updating the package.

If `python3` cannot import the package, the hook looks for a `resultseal`
command on `PATH` with a direct Python interpreter path in its first line.
This includes typical `pipx` and `uv tool` installations. Otherwise, if
[uv](https://docs.astral.sh/uv/) is on `PATH`, the hook runs
`uv run --with 'resultseal>=0.5,<1'`, which can download packages from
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

Save this contract as `.resultseal/contracts/mcp__crm__get_customer.json`
in your project. Replace the file name with the exact tool name from the
host. The hook looks for `.json`, `.yaml`, then `.yml` in that order.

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
| Object missing `name` or `customer_id` | `MISSING_REQUIRED_FIELD` |
| `{"customer_id": "42", "name": "Ada"}` | Passes through unchanged |

For an absence claim, use a separate `not_found` contract with a documented
`not_found_sentinel`. Required fields must still be present. Field checks
verify top-level key presence only. They cannot verify the value of a
customer ID or infer the meaning of a service-specific error flag.

## What the hook can verify

The hook checks only what the host supplies in `tool_response`. It accepts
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
metadata to `resultseal.seal` in your own code. The hook supplies no effect
evidence, so keep it to `found`, `read_complete` and `not_found` claims.

For a guarded tool, an invalid contract or a package loading failure produces
a block with an explanation. Blocks also write one JSON decision or error
event to standard error. A sealed result produces no hook output.

## Updates

To update the plugin manually, run the commands for your host and restart
the session.

```bash
claude plugin marketplace update resultseal && claude plugin update resultseal@resultseal
codex plugin marketplace upgrade resultseal && codex plugin add resultseal@resultseal
```

Update the Python package separately in the environment used by the hook.
