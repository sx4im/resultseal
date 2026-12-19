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

Keys are checked for presence. A present key with a null value counts as
present. A name like `customer.id` means a literal key. Validate nested
structure, value types and business constraints in your integration. Source
and target comparisons are case-sensitive string comparisons. Supply labels
derived independently from the actual tool call.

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

## Absence and effects

- A `not_found` claim needs a `not_found_sentinel` string of 1–256 characters
  to seal. It matches the entire parsed string or **any top-level value**
  of an object. Pick a distinctive signal and keep unrelated text out of
  the candidate payload. The remaining rules still apply.
- For `effect_observed` or `task_complete`, set `effect_evidence_required` to
  `true` to require a nonempty list of `evidence_refs`. The flag defaults to
  `false`. Your integration must check what each reference proves. ResultSeal
  never dereferences it.

See [adapter inputs](ADAPTERS.md), [rule order](PROMOTION_RULES.md) and
[CLI scaffolding](CLI_CONTRACT.md).
