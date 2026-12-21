# Roadmap

## Shipped

The offline core checks JSON, HTTP, MCP, stdio and YAML observations.
Contracts cover identity, freshness, field presence, populated values,
exact strings and booleans, absence signals and evidence references.
The [Python API](README.md#quickstart) and CLI share the same rules.

[Framework examples](README.md#framework-integrations) show where to guard
a tool. The [Claude Code and Codex plugin](plugins/resultseal/README.md)
checks an MCP result after a tool runs. The [replay catalog](docs/specs/FIXTURE_CATALOG.md)
shows expected decisions and reasons for individual backend responses.

## Next, only with user evidence

Start with a [specific tool response](https://github.com/sx4im/resultseal/issues/new?template=add_fixture.md)
and the claim it should support or block. Prefer a reproducible fixture or
contract recipe. Consider a new adapter when the input carries a structural
fact the current adapters cannot express.

A 1.0 release will freeze the Python API alongside the already-stable
contract schema, reason codes, and CLI exit codes once the API has had real
users.

## Forbidden expansion

Do not expand into a hosted service, general agent runtime, dashboard, policy
engine, transaction manager, or universal evaluator.
