# Error and reason codes

Branch on stable uppercase codes. Message text is diagnostic and can change.

## Evaluated observations

`check` returns a decision, a truth state and a tuple of reason codes.
`seal` raises `BlockedObservation` when the decision is blocked.
The [promotion table](PROMOTION_RULES.md) lists every decision code in order,
including cases with two reasons. A blocked CLI check exits 1.

## Rejected inputs

A rejected input has no evaluated truth state. In Python, catch
`ResultSealError` and inspect `.code` and `.exit_code`. Handle
`BlockedObservation` separately.

| Code | CLI exit | What to check |
|---|---|---|
| `INVALID_ARGUMENT` | 2 | Command options, input count or reference clock. |
| `PARSE_FAILED` | 2 | File access, encoding, syntax, duplicate keys or input format. |
| `SCHEMA_INVALID` | 2 | Input field names, types, identity and bounds on individual fields. |
| `CONTRACT_INVALID` | 2 | Contract keys, required fields and freshness configuration. |
| `UNSUPPORTED_CLAIM` | 2 | Whether the claim class is supported by the selected interface. |
| `UNSAFE_INPUT` | 3 | Unsafe YAML features or a path outside a protected root. |
| `LIMIT_EXCEEDED` | 3 | Document size, depth, node count or string length. |

The stage matters. A malformed JSON document raises `PARSE_FAILED` before
evaluation. A malformed JSON string inside a valid HTTP response can instead
produce a blocked `parse_error` decision with the same code. `SCHEMA_INVALID`
can also describe an unusable timestamp during evaluation.

For fixtures, the [replay exit code](CLI_CONTRACT.md#replay-fixtures)
describes whether the expectation matched. An expected rejection can pass.

Document new public codes here and in the changelog, and add a regression test.
