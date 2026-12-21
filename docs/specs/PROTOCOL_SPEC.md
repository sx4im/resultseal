# Observation Integrity Protocol v1

## State vocabulary

| State | Meaning |
|---|---|
| `attempted` | A caller requested an operation. |
| `dispatched` | The request was sent to a tool. |
| `transported` | A response arrived without transport failure. |
| `observed` | A parseable observation was extracted from an identified source. |
| `complete` | The response satisfies the contract's field requirements. |
| `empty` | No usable observation was returned and no explicit not-found proof exists. |
| `not_found` | The source returned an explicit contract-approved absence sentinel. |
| `partial` | A field is missing, empty where a value was required, or different from a declared value. |
| `stale` | The version is too old or the timestamp falls outside the permitted interval. |
| `source_mismatch` | Source or target differs from the contract. |
| `unverified_effect` | A write or task completion lacks independent evidence references. |
| `transport_error` | The transport layer reported failure. |
| `parse_error` | The response could not be parsed under the contract. |
| `unknown` | The available evidence is insufficient to classify the result safely. |
| `sealed` | All contract requirements for the declared claim are satisfied. |

## Promotion principle

Promotion is monotonic toward caution. A result may move from raw to normalized, but no rule may turn missing evidence into positive evidence. `empty`, `partial`, `stale`, `source_mismatch`, `unverified_effect`, `transport_error`, `parse_error`, and `unknown` are blocking states by default.

## Required envelope fields

`schema_version`, `observation_id`, `tool_call_id`, `tool_name`, `target_ref`, `transport_state`, `truth_state`, `source_ref`, `observed_at`, `content_hash`, `evidence_refs`, and `reason_codes`.

## Claim classes

Version 1 accepts `found`, `not_found`, `read_complete`, `effect_observed`, and `task_complete`. The contract declares one claim and the checks it requires. The loader rejects unsupported claim names before evaluation. See the [promotion rules](PROMOTION_RULES.md) for final decision and truth-state pairs.

