# Contract reference

A contract describes one claim. Start with the successful response your tool
actually returns, then list the fields that distinguish it from an error.
For example, save this as `customer.json` and run
`resultseal validate customer.json`.

```json
{
  "schema_version": "1",
  "claim_type": "found",
  "required_fields": ["customer_id", "name"],
  "freshness": {"mode": "not_required"},
  "source_ref": "crm://customers",
  "target_ref": "customer:42"
}
```

Use `resultseal.load_contract` with a mapping, JSON file or restricted YAML
file. Quote the version in YAML. The [v1 schema](../../schemas/contract.v1.json)
describes the file format. The loader rejects unknown contract and freshness
keys. An optional `$schema` string helps editors and is never fetched.

## Required fields

| Key | What to supply |
|---|---|
| `schema_version` | The string `"1"`. |
| `claim_type` | `found`, `not_found`, `read_complete`, `effect_observed` or `task_complete`. |
| `required_fields` | Up to 64 top-level key names, each 1–256 characters. Use `[]` only when any nonempty payload can meet this part of the check. |
| `freshness` | An object with a `mode` from the table below. |
| `source_ref` | An exact source identifier, 1–1,024 characters. |
| `target_ref` | An exact target identifier, 1–1,024 characters. |

`required_fields` checks key presence. A key with a null value counts as
present. Source and target comparisons are case-sensitive. Derive the
observed labels independently from the actual tool call.

## Optional field checks

A list response can have the right keys while its results are empty or
another page remains. This contract requires a populated `items` field
and the boolean `false` in `has_more`.

```json
{
  "schema_version": "1",
  "claim_type": "read_complete",
  "required_fields": [],
  "non_empty_fields": ["items"],
  "required_values": {"has_more": false},
  "freshness": {"mode": "not_required"},
  "source_ref": "api://orders",
  "target_ref": "orders:list"
}
```

Both options require their keys to be present. You can leave those keys
out of `required_fields`. Each option accepts up to 64 top-level field names
of 1–256 characters. A name like `customer.id` is a literal key.

- `non_empty_fields` rejects null, empty or whitespace-only strings, `[]`
  and `{}`. Zero, `false` and populated containers pass this check. For
  example, `[null]` is populated. Validate element types separately.
- `required_values` compares each value exactly with a boolean or a nonblank
  string of 1–256 characters. The number `0` and string `"false"` both fail
  a check for `false`. String comparisons preserve case and whitespace.
  Quote strings such as `"42"` in YAML to keep their type.

These checks apply only when declared. The caller still needs to verify
the source, nested structure and business meaning. For example, a response
with `has_more: false` alone cannot establish that earlier pages were read.
See the [first-page fixture](../../fixtures/orders-first-page.yaml) and
[rule order](PROMOTION_RULES.md).

## Freshness

| `freshness` | Additional input | Behavior |
|---|---|---|
| `{"mode":"not_required"}` | None | Skip time and version checks. |
| `{"mode":"source_version"}` | Set `min_source_version` at the contract root and `source_version` on the observation. | Compare runs of digits numerically and other text lexically. For example, `rev10` follows `rev9`. |
| `{"mode":"max_age_seconds","max_age_seconds":60}` | Supply the original `observed_at` with a UTC offset. | Accept ages from zero through the limit, inclusive. Block future timestamps. |

The age limit is an integer from 0 through 31,536,000. The minimum version
is a string of 1–256 characters. For cached responses, preserve the
timestamp of collection. An omitted timestamp defaults to the evaluation
clock and cannot reveal the age of a cache entry. Pin `now` in Python or
`--now` in the CLI for reproducible checks.

Version comparison uses the decimal digits in [Unicode 18.0](https://www.unicode.org/versions/Unicode18.0.0/),
regardless of the Python or browser version. For example, `rev٠٩` and
`rev9` compare equal and both precede `rev10`. A superscript such as `²`
counts as text. When either run is text, compare the original code points.

Use a calendar date and time with `Z` or a numeric UTC offset, for example
`2026-08-21T15:07:00.123456+03:07`. Use hours `00` through `23`. For
midnight at the end of August 21, write `2026-08-22T00:00:00Z` in UTC.
Age checks block `24:00` with `SCHEMA_INVALID`.

Offsets may include whole seconds. Age checks reject malformed offsets,
fractional offsets and any nonzero digits beyond microsecond precision.
Extra trailing zeros are safe.
Quote timestamps in YAML to preserve the original text for validation.

## Absence and effects

A `not_found` claim needs a `not_found_sentinel` string of 1–256 characters
to seal. It matches the entire parsed string or **any top-level value**
of an object. Pick a distinctive signal and keep unrelated text out of
the candidate payload. The remaining rules still apply.

Both `effect_observed` and `task_complete` require evidence. Your integration
must verify the effect or completion independently, then supply a nonempty
list of `evidence_refs` on the observation, alongside `body` or
`structuredContent`. References inside the payload do not count. ResultSeal
checks that references exist without following them. To require a specific
status, add `"required_values": {"status": "done"}` to the contract.
For example, a queue receipt proves submission. For `task_complete`, verify
the final outcome and reference that verification.

### Upgrading existing v1 contracts

In 0.5.1 and earlier, a hand-written contract could omit
`effect_evidence_required` or set it to `false` to skip this check. For effect
and task claims, omission now means `true`. Explicit `false` makes the
contract invalid (`CONTRACT_INVALID`, CLI exit 2). Remove that setting or
set it to `true`, and supply verified references for each call. An otherwise
valid observation without them blocks with `UNVERIFIED_EFFECT` (CLI
`check` exit 1). Contracts generated by `resultseal init` already set the
flag to `true` for both claims.

For `found`, `read_complete` and `not_found`, the flag defaults to `false`
and has no effect on the decision. If supplied, the flag must always be
a boolean.

See [adapter inputs](ADAPTERS.md), [rule order](PROMOTION_RULES.md) and
[CLI scaffolding](CLI_CONTRACT.md).
