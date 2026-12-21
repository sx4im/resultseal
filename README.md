<p align="center">
  <img src="https://raw.githubusercontent.com/sx4im/resultseal/master/docs/logo.png" width="120" height="120" alt="ResultSeal logo" />
</p>

<h1 align="center">ResultSeal</h1>

<p align="center">
  Python validation for AI agent and MCP tool results.
</p>

<p align="center">
  <a href="https://github.com/sx4im/resultseal/actions/workflows/ci.yml"><img src="https://github.com/sx4im/resultseal/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://pypi.org/project/resultseal/"><img src="https://img.shields.io/pypi/v/resultseal.svg" alt="PyPI" /></a>
  <a href="https://pypi.org/project/resultseal/"><img src="https://img.shields.io/pypi/pyversions/resultseal.svg" alt="Python versions" /></a>
  <a href="https://github.com/sx4im/resultseal/blob/master/LICENSE"><img src="https://img.shields.io/badge/license-MIT-yellow.svg" alt="MIT license" /></a>
  <a href="https://sx4im.github.io/resultseal/"><img src="https://img.shields.io/badge/playground-live-blue.svg" alt="Live playground" /></a>
</p>

**Can your agent tell a customer that order 991 shipped?** Two cached
responses say `shipped`. Both have the right order ID. One predates the
revision your application trusts.

[Try the stale response](https://sx4im.github.io/resultseal/?preset=stale_revision) ·
[Compare the fresh response](https://sx4im.github.io/resultseal/?preset=fresh_revision) ·
[Share a case](https://github.com/sx4im/resultseal/issues/new?template=add_fixture.md)

ResultSeal checks a tool response against a contract you write in Python,
JSON or YAML. It returns a decision and reason codes before your application
passes data to an agent. Use it in a Python tool, at an MCP client, or in CI.
The core runs offline on Python 3.11+ with one runtime dependency, PyYAML.

## Quickstart

```bash
python -m pip install --upgrade "resultseal>=0.6.1,<1"
```

Run this in any directory. The sample responses differ only in their
source revision. The same contract checks the ID, status and minimum revision.

```python
import resultseal

shipping = resultseal.load_contract({
    "schema_version": "1",
    "claim_type": "read_complete",
    "required_fields": [],
    "required_values": {"order_id": "991", "status": "shipped"},
    "freshness": {"mode": "source_version"},
    "min_source_version": "revision-12",
    "source_ref": "cache://orders",
    "target_ref": "order:991",
})

for version in ("revision-9", "revision-12"):
    response = {
        "kind": "json",
        "source_ref": "cache://orders",
        "target_ref": "order:991",
        "source_version": version,
        "body": {"order_id": "991", "status": "shipped"},
    }
    result = resultseal.check(response, shipping)
    print(version, result.decision, result.reason_codes[0])

# revision-9 blocked STALE_OBSERVATION
# revision-12 sealed SEALED_WITH_REQUIRED_EVIDENCE
```

Use the real source version supplied by the backend. A stale result calls
for a new observation. Changing the version label would hide the problem.

## Check a customer lookup

Use `check` to inspect a decision, or `seal` to return the accepted payload.
Continue in the same Python session. This lookup requires the exact ID
and a populated name. A successful HTTP status alone is insufficient.

```python
contract = resultseal.load_contract({
    "schema_version": "1",
    "claim_type": "found",
    "required_fields": [],
    "non_empty_fields": ["name"],
    "required_values": {"customer_id": "42"},
    "freshness": {"mode": "not_required"},
    "source_ref": "crm://customers",
    "target_ref": "customer:42",
})

def lookup(body):
    return {
        "kind": "http_json",
        "status_code": 200,
        "source_ref": "crm://customers",
        "target_ref": "customer:42",
        "body": body,
    }

customer = {"customer_id": "42", "name": "Ada"}
resultseal.seal(lookup(customer), contract)  # -> {'customer_id': '42', 'name': 'Ada'}

blank = resultseal.check(lookup({"customer_id": "42", "name": " "}), contract)
blank.reason_codes  # -> ('EMPTY_REQUIRED_FIELD',)

partial = resultseal.check(lookup({"customer_id": "42"}), contract)
partial.sealed        # -> False
partial.reason_codes  # -> ('MISSING_REQUIRED_FIELD',)

try:
    resultseal.seal(lookup([]), contract)
except resultseal.BlockedObservation as blocked:
    print(blocked)
    # observation blocked as empty: EMPTY_WITHOUT_NOT_FOUND_SENTINEL
```

A blocked observation is valid input that failed a rule. Invalid or unsafe
input raises `resultseal.ResultSealError`. Keep both paths out of the tool's
success response.

## When can an agent claim absence?

If your backend explicitly returns a known value for a missing customer,
declare a separate `not_found` contract. A sentinel can match the whole
string or any top-level value. Pin it to the `status` field as well so an
unrelated comment cannot establish absence.

```python
absence = resultseal.load_contract({
    "schema_version": "1",
    "claim_type": "not_found",
    "required_fields": [],
    "freshness": {"mode": "not_required"},
    "source_ref": "crm://customers",
    "target_ref": "customer:42",
    "not_found_sentinel": "NOT_FOUND",
    "required_values": {"status": "NOT_FOUND"},
})

resultseal.check(lookup({"status": "NOT_FOUND"}), absence).sealed  # -> True
resultseal.check(lookup([]), absence).sealed                       # -> False
resultseal.check(lookup({"note": "NOT_FOUND"}), absence).sealed    # -> False
```

[Try the explicit sentinel](https://sx4im.github.io/resultseal/?preset=sentinel_found)
and change the response body to `[]` to see the decision change.

## What a contract checks

| Observation | Contract or adapter condition | Result |
|---|---|---|
| HTTP 200 with `[]` | No usable payload | Blocked, `EMPTY_WITHOUT_NOT_FOUND_SENTINEL` |
| HTTP 404 with a JSON error | Failed HTTP transport | Blocked, `TRANSPORT_FAILED` |
| [Slack returns `ok: false`](https://sx4im.github.io/resultseal/?preset=slack_ok_false) | The contract requires `channel`, which is missing | Blocked, `MISSING_REQUIRED_FIELD` |
| [MCP returns `isError: true`](https://sx4im.github.io/resultseal/?preset=mcp_error) | Tool reports a protocol error | Blocked, `PROTOCOL_CONFLICT` |
| [Empty Stripe customer list](https://sx4im.github.io/resultseal/?preset=stripe_empty_list) | The contract needs a populated `data` field | Blocked, `EMPTY_REQUIRED_FIELD` |
| [More pages available](https://sx4im.github.io/resultseal/?preset=orders_first_page) | `has_more` must equal `false` | Blocked, `REQUIRED_VALUE_MISMATCH` |
| [Job still running](https://sx4im.github.io/resultseal/?preset=task_running) | The required status is `done` | Blocked, `REQUIRED_VALUE_MISMATCH` |
| [Cached revision 9](https://sx4im.github.io/resultseal/?preset=stale_revision) | Minimum revision is 12 | Blocked, `STALE_OBSERVATION` |
| Observation identifies `customer:7` | Contract expects `customer:42` | Blocked, `TARGET_MISMATCH` |
| Write returns a status without a reference | Effect contract requires `evidence_refs` | Blocked, `UNVERIFIED_EFFECT` |

A seal means the declared checks passed. A nonempty error object can
pass a weak contract. Choose the checks that support the claim.

- `required_fields` checks that keys exist. A null value is still present.
- `non_empty_fields` rejects null, blank strings, empty arrays and empty
  objects. Both `false` and `0` count as populated.
- `required_values` compares exact booleans or nonblank strings. The string
  `"false"` differs from the boolean `false`.

All three use literal top-level keys. Use a schema validator for nested
structure and types. For a [paginated list](https://sx4im.github.io/resultseal/?preset=orders_first_page),
`has_more: false` establishes only that no further page was reported. Your
application must still collect the earlier pages.

Supply the actual source, target and evidence references. ResultSeal compares
labels without authenticating their origin. For cached responses, preserve
the original `observed_at` or `source_version`. Omitting `observed_at` uses
the evaluation clock.

Run [the freshness example](https://github.com/sx4im/resultseal/blob/master/examples/freshness_window.py)
with `python examples/freshness_window.py` from a checkout. It holds the
clock fixed so you can see why a record exactly 60 seconds old passes a
60-second limit while an older record or a future timestamp fails.

## Guard tools and MCP responses

`@seal_tool` wraps a synchronous or asynchronous Python function. For MCP
responses, use `check_mcp_result` or `seal_mcp_result`. This example guards
one fixed lookup using the contract above.

```python
@resultseal.seal_tool(contract)
def get_customer_42():
    return {"customer_id": "42", "name": "Ada"}

get_customer_42()  # -> {'customer_id': '42', 'name': 'Ada'}

response = {"structuredContent": customer, "isError": False}
payload = resultseal.seal_mcp_result(
    response, contract, source_ref="crm://customers", target_ref="customer:42"
)
payload  # -> {'customer_id': '42', 'name': 'Ada'}
```

Use the real identity from the response or client. When neither supplies
it, the wrappers fall back to the contract labels. A fixed label cannot
detect that a backend returned a different customer.

MCP structured content takes priority. [Serialized JSON in MCP text](https://sx4im.github.io/resultseal/?preset=mcp_text)
can also supply an object or array. Unfinished calls and reported errors
block. For large JSON or HTTP bodies, use `resultseal.parse_json_body(text)`
before assigning the object or array to `body`. The parser checks document
size, duplicate keys and per-field limits.

### Verify a write or completion

For `task_complete` and `effect_observed`, verify the outcome independently.
Supply `evidence_refs` on the observation or as a keyword argument to the MCP
wrapper. ResultSeal checks for references without following them. A job
receipt can prove submission while the job is still running.

For a bodyless HTTP 204 response, compare the [empty response](https://github.com/sx4im/resultseal/blob/master/fixtures/empty-body-effect.yaml)
with a [record of the observed HTTP status](https://github.com/sx4im/resultseal/blob/master/fixtures/effect-with-recorded-facts.yaml).
The latter documents the status. To claim that a resource was deleted,
verify its state independently and reference that check.

```python
job = resultseal.load_contract({
    "schema_version": "1",
    "claim_type": "task_complete",
    "required_fields": [],
    "required_values": {"job_id": "27", "status": "done"},
    "freshness": {"mode": "not_required"},
    "source_ref": "mcp://exports",
    "target_ref": "job:27",
})
done = {"structuredContent": {"job_id": "27", "status": "done"}}
pending = resultseal.check_mcp_result(done, job)
pending.reason_codes  # -> ('UNVERIFIED_EFFECT',)

# This example assumes the caller independently verified the completed export.
verified = resultseal.check_mcp_result(done, job, evidence_refs=["audit://jobs/27/readback"])
verified.sealed  # -> True
```

[Upgrading from 0.5.1 or earlier](https://github.com/sx4im/resultseal/blob/master/docs/specs/CONFIG_CONTRACT.md#upgrading-existing-v1-contracts)
covers the mandatory evidence check and how to migrate existing contracts.

## Command line

This shell example creates a contract from a sample, then checks an empty
response. Run it in a fresh directory. The last command exits with code 1
and prints `EMPTY_WITHOUT_NOT_FOUND_SENTINEL`.

```bash
echo '{"customer_id":"42","name":"Ada"}' | resultseal init - \
  --tool get_customer --source-ref crm://customers --target-ref customer:42 \
  --out customer.json
resultseal validate customer.json
echo '{"kind":"json","source_ref":"crm://customers","target_ref":"customer:42","body":[]}' | \
  resultseal check - --contract customer.json
```

Review the generated fields before using a contract. A sample cannot tell
you which fields are essential or what proves a write. To start with a
template, run `resultseal init --list-templates` and
`resultseal init --template github-issue --stdout`.

### Replay fixtures in CI

From a [source checkout](https://github.com/sx4im/resultseal/blob/master/CONTRIBUTING.md),
replay the shipping example, compare absence signals, then run the whole suite.

```bash
resultseal replay fixtures/shipping-stale.yaml fixtures/shipping-fresh.yaml
resultseal replay fixtures/empty-result.yaml fixtures/explicit-not-found.yaml
resultseal replay fixtures/
resultseal replay fixtures/ --format junit > resultseal-junit.xml
resultseal replay fixtures/ --format sarif > resultseal.sarif
```

A fixture passes if the actual result matches its expectation. A correctly
blocked response counts as a match. The [fixture catalog](https://github.com/sx4im/resultseal/blob/master/docs/specs/FIXTURE_CATALOG.md)
covers SQL, Redis, DynamoDB, Stripe, Slack, GraphQL, kubectl and other cases.

| Exit | `check` | `replay` | `validate` and `init` |
|---|---|---|---|
| 0 | Sealed | All expectations matched | Valid or created |
| 1 | Blocked | At least one mismatch | Unused |
| 2 | Invalid input or contract | Invalid fixture | Invalid input or invocation |
| 3 | Unsafe input or limit exceeded | Unsafe fixture document | Unsafe input or path |

Use `--now` with a timezone-aware timestamp for repeatable age checks.
`check --format json` and `CheckResult.record()` produce the same decision
record for the same inputs and clock. The fingerprint covers that record.
Keep identifiers free of secrets and use `--redact FIELD` for named fields.
See the [CLI reference](https://github.com/sx4im/resultseal/blob/master/docs/specs/CLI_CONTRACT.md)
and [report formats](https://github.com/sx4im/resultseal/blob/master/docs/specs/REPORT_FORMAT.md).

## Framework integrations

For a Python tool, put the guard between the backend call and the tool's
return statement. Other runtimes can send one JSON observation on stdin to
`resultseal check - --contract customer.json --format json`. Forward the
original payload only if the process exits 0 and the output is a JSON
record with `"decision": "sealed"`. Withhold the payload if the process
fails, times out or returns unreadable output.

The examples share [a customer contract](https://github.com/sx4im/resultseal/blob/master/examples/customer_contract.json).
The test suite checks the guards without installing the frameworks. To run
a full example from a checkout, install the optional packages named in
its docstring and run the file with Python.

| Framework | Example | Hook point |
|---|---|---|
| LangChain | [`langchain_tool_guard.py`](https://github.com/sx4im/resultseal/blob/master/examples/langchain_tool_guard.py) | `@tool` |
| LangGraph | [`langgraph_tool_guard.py`](https://github.com/sx4im/resultseal/blob/master/examples/langgraph_tool_guard.py) | `ToolNode` inside a `StateGraph` |
| LlamaIndex | [`llamaindex_tool_guard.py`](https://github.com/sx4im/resultseal/blob/master/examples/llamaindex_tool_guard.py) | `FunctionTool` |
| OpenAI Agents SDK | [`openai_agents_tool_guard.py`](https://github.com/sx4im/resultseal/blob/master/examples/openai_agents_tool_guard.py) | `@function_tool(failure_error_function=...)`, invoked offline with `ToolContext` |
| CrewAI | [`crewai_tool_guard.py`](https://github.com/sx4im/resultseal/blob/master/examples/crewai_tool_guard.py) | `crewai.tools.tool` |
| Pydantic-AI | [`pydantic_ai_guard.py`](https://github.com/sx4im/resultseal/blob/master/examples/pydantic_ai_guard.py) | `@agent.tool_plain`, run offline with `TestModel` |
| smolagents | [`smolagents_tool_guard.py`](https://github.com/sx4im/resultseal/blob/master/examples/smolagents_tool_guard.py) | `@tool` |
| AutoGen | [`autogen_tool_guard.py`](https://github.com/sx4im/resultseal/blob/master/examples/autogen_tool_guard.py) | `AssistantAgent` tools, run offline with `ReplayChatCompletionClient` |

## Claude Code and Codex plugin

The [plugin](https://github.com/sx4im/resultseal/tree/master/plugins/resultseal)
checks MCP results after a tool runs when a matching contract exists in
`.resultseal/contracts/`. A block replaces the result in Codex and adds
feedback alongside the original result in Claude Code. It cannot undo a
tool's side effects. Use a Python guard inside the tool when the host must
never receive a blocked payload.

Follow the [plugin setup guide](https://github.com/sx4im/resultseal/blob/master/plugins/resultseal/README.md)
for installation, hook trust, and the optional `uv` package download.

## Reference

- [Adapter inputs](https://github.com/sx4im/resultseal/blob/master/docs/specs/ADAPTERS.md) and [contract fields](https://github.com/sx4im/resultseal/blob/master/docs/specs/CONFIG_CONTRACT.md)
- [Rule order](https://github.com/sx4im/resultseal/blob/master/docs/specs/PROMOTION_RULES.md) and [reason codes](https://github.com/sx4im/resultseal/blob/master/docs/specs/ERROR_CODES.md)
- [Architecture](https://github.com/sx4im/resultseal/blob/master/docs/specs/ARCHITECTURE.md), [limits](https://github.com/sx4im/resultseal/blob/master/docs/specs/THREAT_MODEL.md) and [design decisions](https://github.com/sx4im/resultseal/blob/master/docs/decision-log.md)
- [Release notes](https://github.com/sx4im/resultseal/blob/master/CHANGELOG.md) and [roadmap](https://github.com/sx4im/resultseal/blob/master/ROADMAP.md)

## Get help or contribute

[Ask a question](https://github.com/sx4im/resultseal/discussions),
[report a bug](https://github.com/sx4im/resultseal/issues/new/choose), or
[propose a fixture](https://github.com/sx4im/resultseal/issues/new?template=add_fixture.md).
If a tool surprised you, a small fixture with fictional data makes a useful
first contribution. The [contributor guide](https://github.com/sx4im/resultseal/blob/master/CONTRIBUTING.md)
walks through setup, a focused test and the pull request checklist.

[MIT license](https://github.com/sx4im/resultseal/blob/master/LICENSE)
