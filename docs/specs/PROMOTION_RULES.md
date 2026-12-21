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
| The tool reported a protocol conflict such as MCP `isError: true` | `unknown` | `PROTOCOL_CONFLICT` |
| A caller supplied an envelope already classified as empty, partial, stale, mismatched, unverified or unknown | The supplied blocking state | `SCHEMA_INVALID` |
| Payload is null, blank text, `[]` or `{}` | `empty` | `EMPTY_WITHOUT_NOT_FOUND_SENTINEL` |
| A populated `not_found` response lacks the configured sentinel | `observed` | `EMPTY_WITHOUT_NOT_FOUND_SENTINEL` |
| Source, target or both differ | `source_mismatch` | `SOURCE_MISMATCH`, `TARGET_MISMATCH` or both in that order |
| A required source version is absent | `unknown` | `MISSING_REQUIRED_FIELD` and `STALE_OBSERVATION` |
| The version is below the minimum | `stale` | `STALE_OBSERVATION` |
| An age check cannot parse the supplied timestamp with a time zone | `unknown` | `SCHEMA_INVALID` |
| The observation is too old or in the future | `stale` | `STALE_OBSERVATION` |
| A top-level key required by the contract or MCP output schema is missing | `partial` | `MISSING_REQUIRED_FIELD` |
| Claim is `effect_observed` or `task_complete` and the envelope has no evidence references | `unverified_effect` | `UNVERIFIED_EFFECT` |
| All checks pass for `not_found` | `not_found` | `SEALED_WITH_REQUIRED_EVIDENCE` |
| All checks pass for any other claim | `sealed` | `SEALED_WITH_REQUIRED_EVIDENCE` |

The JSON values `false` and `0` are usable scalar observations. A nonempty
object containing an empty array is also populated. For example, the
[Stripe case](../../fixtures/stripe-empty-list.yaml) blocks as `partial`
because its list envelope lacks the required customer fields. Requiring
only the `data` key would allow that response through.

For an effect or task claim, a payload such as `{"status":"pending"}`
can satisfy a required `status` key. It still blocks without evidence.
The caller must verify the outcome before supplying
[evidence references](CONFIG_CONTRACT.md#absence-and-effects).

To compare empty and explicitly absent records, run this from a checkout.

```bash
resultseal replay fixtures/empty-result.yaml fixtures/explicit-not-found.yaml
```

See the [fixture catalog](FIXTURE_CATALOG.md) for more cases and
[error codes](ERROR_CODES.md) for failures before evaluation.
