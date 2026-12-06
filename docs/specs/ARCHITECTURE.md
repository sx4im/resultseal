# Architecture

```text
raw tool result
      |
      v
normalizer -----> bounded metadata + parsed observation
      |
      v
ObservationEnvelope
      |
      v
pure promotion rules <----- Contract
      |
      +---- sealed / blocked / unknown
      |
      v
deterministic report and stable CLI exit code
```

## Modules

| Module | Responsibility | Must not do |
|---|---|---|
| `models.py` | Typed enums and immutable envelope models | Perform I/O or policy decisions |
| `normalize.py` | Convert HTTP, MCP, and stdio inputs | Declare semantic success merely from transport status |
| `rules.py` | Pure promotion and reason-code logic | Call network services or models |
| `contracts.py` | Load and validate declarative contracts | Evaluate arbitrary expressions |
| `fixtures.py` | Safe bounded fixture loading | Follow imports, URLs, or code |
| `report.py` | Stable JSON, Markdown, JUnit XML, SARIF 2.1.0, and structured decision/error events | Add nondeterministic timestamps by default |
| `api.py` | In-process entrypoint: `check`, `seal`, `load_contract` | Diverge from the CLI pipeline or raise on a blocked decision from `check` |
| `wrappers.py` | Zero-dependency drop-in tool decorator (`seal_tool`) and MCP helpers (`mcp_adapter_input`, `check_mcp_result`, `seal_mcp_result`) | Import agent frameworks/MCP SDKs or bypass the `check`/`seal` pipeline |
| `scaffold.py` | Pure-data contract templates, fail-closed sample inference, and path-safe writing for `resultseal init` | Infer contracts from errored/empty samples or write outside allowed paths |
| `cli.py` | User-facing commands and exit codes | Hide failures or swallow exceptions |

## Data flow invariant

Every result starts as untrusted raw input. Normalization may establish structural facts. Only the pure rules engine may determine eligibility. A `sealed` result must contain the reason and evidence references that made it eligible. A model-generated claim is metadata only.

## Dependency policy

Prefer the standard library. Every non-standard dependency requires a documented reason, license check, security review, and offline installation test. No dependency may be used to execute user-provided code.

