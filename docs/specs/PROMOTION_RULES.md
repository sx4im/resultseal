# Promotion rules

The engine evaluates a normalized observation and its parsed payload against
one [contract](CONFIG_CONTRACT.md) and a reference clock. These inputs fully
determine the result. A decision is either `blocked` or `sealed`. The truth
state describes the observation. A loader or adapter can also reject invalid
input before an evaluation exists.

## Which rule wins?

The first matching row decides. Rows above the last two block the claim.

| Condition | Truth state | Reason codes |
|---|---|---|
| Only an attempt or dispatch is recorded | `unknown` | `NO_DISPATCH` |
| Transport failed | `unknown` | `TRANSPORT_FAILED` |
| The adapter classified the payload as unparseable | `parse_error` | `PARSE_FAILED` |
| The MCP tool reported an error or supplied a `resultType` other than `complete` | `unknown` | `PROTOCOL_CONFLICT` |
| A caller supplied an envelope already classified as empty, partial, stale, mismatched, unverified or unknown | The supplied blocking state | `SCHEMA_INVALID` |
| Payload is null, blank text, `[]` or `{}` | `empty` | `EMPTY_WITHOUT_NOT_FOUND_SENTINEL` |
| A populated `not_found` response lacks the configured sentinel | `observed` | `EMPTY_WITHOUT_NOT_FOUND_SENTINEL` |
| Source, target or both differ | `source_mismatch` | `SOURCE_MISMATCH`, `TARGET_MISMATCH` or both in that order |
| A required source version is absent | `unknown` | `MISSING_REQUIRED_FIELD` and `STALE_OBSERVATION` |
| The version is below the minimum | `stale` | `STALE_OBSERVATION` |
| An age check cannot parse the supplied timestamp with a time zone | `unknown` | `SCHEMA_INVALID` |
| The observation is too old or in the future | `stale` | `STALE_OBSERVATION` |
| A top-level key named by `required_fields`, `non_empty_fields`, `required_values` or MCP output schema requirements is missing | `partial` | `MISSING_REQUIRED_FIELD` |
| A value named by `non_empty_fields` is null, blank text, `[]` or `{}` | `partial` | `EMPTY_REQUIRED_FIELD` |
| A value differs in type or value from a boolean or string declared in `required_values` | `partial` | `REQUIRED_VALUE_MISMATCH` |
| Claim is `effect_observed` or `task_complete` and the envelope has no evidence references | `unverified_effect` | `UNVERIFIED_EFFECT` |
| All checks pass for `not_found` | `not_found` | `SEALED_WITH_REQUIRED_EVIDENCE` |
| All checks pass for any other claim | `sealed` | `SEALED_WITH_REQUIRED_EVIDENCE` |

The JSON values `false` and `0` both count as populated. A nonempty object
containing an empty array is also populated. In the
[Stripe case](../../fixtures/stripe-empty-list.yaml), the response has
`"object": "list"` and a `data` key. The contract names `data` in
`non_empty_fields`, so `"data": []` blocks with `EMPTY_REQUIRED_FIELD`.
Checking only for the presence of `data` would let that response through.

The [running task](../../fixtures/task-still-running.yaml) has an evidence
reference, but its status is `running`. The contract requires `done`, so it
blocks with `REQUIRED_VALUE_MISMATCH`. A matching status still requires the
caller to verify the outcome and supply
[evidence references](CONFIG_CONTRACT.md#absence-and-effects).

To compare empty and explicitly absent records, run this from a checkout.

```bash
resultseal replay fixtures/empty-result.yaml fixtures/explicit-not-found.yaml
```

See the [fixture catalog](FIXTURE_CATALOG.md) for more cases and
[error codes](ERROR_CODES.md) for failures before evaluation.
