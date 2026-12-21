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
      +---- sealed / blocked
      |
      v
deterministic report and stable CLI exit code
```

## Modules

| Module | Responsibility | Must not do |
|---|---|---|
| `models.py` | Typed enums and immutable envelope models | Perform I/O or policy decisions |
| `safeio.py` | Bound local input, parse JSON bodies and load restricted YAML | Fetch remote resources or treat parsing as verification |
| `normalize.py` | Normalize [supported inputs](ADAPTERS.md) | Declare semantic success merely from transport status |
| `rules.py` | Pure promotion and reason-code logic | Call network services or models |
| `contracts.py` | Load and validate declarative contracts | Evaluate arbitrary expressions |
| `fixtures.py` | Safe bounded fixture loading | Follow imports, URLs, or code |
| `report.py` | Stable JSON, Markdown, JUnit XML, SARIF 2.1.0, and structured decision/error events | Add nondeterministic timestamps by default |
| `api.py` | In-process functions `check`, `seal`, `load_contract` | Diverge from the CLI pipeline or raise on a blocked decision from `check` |
| `wrappers.py` | Tool decorator (`seal_tool`) and MCP helpers (`mcp_adapter_input`, `check_mcp_result`, `seal_mcp_result`) | Import agent frameworks/MCP SDKs or bypass the `check`/`seal` pipeline |
| `scaffold.py` | Pure-data contract templates, fail-closed sample inference, and path-safe writing for `resultseal init` | Infer contracts from errored/empty samples or write outside allowed paths |
| `cli.py` | User-facing commands and exit codes | Hide failures or swallow exceptions |

## Data flow invariant

Every result starts as untrusted raw input. Normalization may establish structural facts. Only the pure rules engine may determine eligibility. The decision is `sealed` or `blocked`. The truth state can be `unknown` on a blocked result. An invalid input can fail before either decision exists. A model-generated claim alone cannot establish a fact.

## Dependency policy

Prefer the standard library. Every non-standard dependency requires a documented reason, license check, security review, and offline installation test. No dependency may be used to execute user-provided code.

