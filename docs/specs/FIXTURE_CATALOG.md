# Fixture Catalog

From a checkout, run `resultseal replay fixtures/` or pass a single file.
Each case includes the input and its expected outcome. Evaluated cases
include a contract. Rejection cases test preparation and may omit it.
The [matrix test](../../tests/test_fixture_matrix.py) checks every case in CI.
See the [contributor guide](../../CONTRIBUTING.md#add-a-fixture) to add one.

## Core semantics

| Fixture | Expected state | Expected result |
|---|---|---|
| `empty-result.yaml` | `empty` | Block not-found promotion. |
| `explicit-not-found.yaml` | `not_found` | Seal when the status matches the sentinel and the source and target match. |
| `partial-response.yaml` | `partial` | Block. |
| `stale-response.yaml` | `stale` | Block. |
| `wrong-target.yaml` | `source_mismatch` | Block (`TARGET_MISMATCH`). |
| `unverified-write.yaml` | `unverified_effect` | Block effect claim. |
| `no-dispatch-success-claim.yaml` | `unknown` | Block task success. |
| `complete-fresh-result.yaml` | `sealed` | Seal when contract evidence is satisfied. |
| `malformed-json.yaml` | `parse_error` | Block and return stable diagnostic. |
| `unsafe-input.yaml` | unsafe-input error | Reject before evaluation. |

## Integration lessons

| Fixture | Expected state | Expected result |
|---|---|---|
| `bare-json-payload.yaml` | `empty` | Block because the payload belongs under `body`. |
| `empty-body-effect.yaml` | `empty` | Block because the response body is empty. |
| `effect-with-recorded-facts.yaml` | `sealed` | Seal under this contract because the status was recorded and an evidence reference supplied. |
| `shipping-stale.yaml` | `stale` | Revision 9 is older than the required revision 12 even though the order and status match. |
| `shipping-fresh.yaml` | `sealed` | The same order and status at revision 12 meet all requirements. |
| `orders-first-page.yaml` | `partial` | Block a complete read while `has_more` is true (`REQUIRED_VALUE_MISMATCH`). |
| `task-still-running.yaml` | `partial` | A poll record cannot satisfy the required status of `done` (`REQUIRED_VALUE_MISMATCH`). |
| `mcp-text-customer.yaml` | `sealed` | Decode the MCP text, check the exact customer ID and require a populated name. |

## Real-world backends

| Fixture | Backend response | Expected state | Expected result |
|---|---|---|---|
| `sql-empty-query.yaml` | SQL query returning no rows (`[]`) | `empty` | Block because zero rows alone cannot establish absence. |
| `redis-nil-response.yaml` | Redis `GET` key miss (`nil`) | `empty` | Block because a cache miss leaves existence unresolved. |
| `elasticsearch-zero-hits.yaml` | Search with `hits.total.value: 0` | `partial` | Block (`MISSING_REQUIRED_FIELD`). The zero-hit envelope lacks the required fields. |
| `dynamodb-empty-query.yaml` | DynamoDB `Query` with `Items: []`, `Count: 0` | `partial` | Block (`EMPTY_REQUIRED_FIELD`). A count is present but the list is empty. |
| `graphql-error-200.yaml` | GraphQL HTTP 200 with `data: null` and `errors` | `partial` | Block (`EMPTY_REQUIRED_FIELD`). This contract requires populated `data`. |
| `http-404-structured-error.yaml` | HTTP 404 with a JSON error body | `unknown` | Block (`TRANSPORT_FAILED`). This status fails the transport check. |
| `slack-ok-false-200.yaml` | Slack Web API HTTP 200 with `ok: false` and `error` | `partial` | Block (`MISSING_REQUIRED_FIELD`). The channel field is missing. |
| `kubectl-no-resources.yaml` | `kubectl get pods -l app=api` exiting 0 with empty stdout and `No resources found` on stderr | `empty` | Block (`EMPTY_WITHOUT_NOT_FOUND_SENTINEL`). The command returned no payload. |
| `stripe-empty-list.yaml` | Stripe list endpoint HTTP 200 with `object: list` and `data: []` | `partial` | Block (`EMPTY_REQUIRED_FIELD`). The response has the right object type but contains no customers. |
