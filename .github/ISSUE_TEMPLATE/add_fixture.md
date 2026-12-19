---
name: New test fixture
about: Describe a surprising tool response and the claim it should support or block
labels: ["enhancement", "good first issue", "testing"]
---

### Scenario

Which tool or protocol returned the result? What could someone conclude
incorrectly? Include a minimal example with fictional data. Remove identifiers,
credentials and internal URLs.

### Expected result

Which fields, source, target or evidence should the contract require?
Give the decision, truth state and reason codes if you know them. A rejection
during input preparation has no truth state.

### Implementation checklist

- [ ] Add a self-contained case under `fixtures/`.
- [ ] Update `docs/specs/FIXTURE_CATALOG.md` and the fixture row and totals in `docs/index.html`.
- [ ] Run `python -m resultseal replay fixtures/`.
- [ ] Run `python -m pytest tests/test_fixture_matrix.py tests/test_playground.py -rs`.

See the [contributor guide](https://github.com/sx4im/resultseal/blob/master/CONTRIBUTING.md) for setup.
