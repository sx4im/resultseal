# Contributing to ResultSeal

A small, reproducible example is a useful first contribution. Has a tool
ever reported success without returning what you needed? Show what it
returned, what someone might conclude, and what evidence was missing.

## Pick a task

[Describe a surprising response](https://github.com/sx4im/resultseal/issues/new?template=add_fixture.md)
or [add a replay fixture](#add-a-fixture) directly. A useful pair of examples
changes one fact. In the [shipping cases](docs/specs/FIXTURE_CATALOG.md#integration-lessons),
only the cache revision changes.

If you choose an [open issue](https://github.com/sx4im/resultseal/issues),
check recent comments and linked pull requests. Leave a comment when you start
so someone else can pick a different task. For help with a contract or ideas
for a new adapter, use [Discussions](https://github.com/sx4im/resultseal/discussions).
Report sensitive issues through [SECURITY.md](SECURITY.md).

## Make your first change

You need Python 3.11 or later. Install Node.js 22 to run the same browser
engine tests as CI. The Python package works without Node.

1. [Fork ResultSeal](https://github.com/sx4im/resultseal/fork) and clone your
   fork. Replace `YOUR_USERNAME` with your GitHub username.
2. Create a branch from `master` and set up a virtual environment.

```bash
git clone https://github.com/YOUR_USERNAME/resultseal.git
cd resultseal
git switch -c my-first-change
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

On Windows, use `py -m venv .venv` and activate with
`.venv\Scripts\Activate.ps1` in PowerShell.

3. Replay an existing case before editing.

```bash
python -m resultseal replay fixtures/stripe-empty-list.yaml
```

A `MATCH` means the result agrees with the expectation. Stripe returned an
empty `data` array inside a nonempty object. The contract requires a
populated `data` field. The observation is `partial` and the claim is
`blocked` with `EMPTY_REQUIRED_FIELD`.
You can reproduce it without an account or credentials.

## Add a fixture

1. Copy [the Stripe fixture](fixtures/stripe-empty-list.yaml) or choose a
   closer example in the [catalog](docs/specs/FIXTURE_CATALOG.md). Give the
   file and fixture a distinct name. Use fictional data and remove all tokens,
   headers, personal information and internal URLs.
2. Write the smallest input and contract that reproduce the case. Choose the
   expected decision, truth state and reason codes from the
   [promotion rules](docs/specs/PROMOTION_RULES.md). Specify a stable source
   version when a test needs to demonstrate stale data without a clock.
3. Add a catalog row and a row with the matching `data-outcome` to
   [docs/index.html](docs/index.html). Update the page totals and filter
   counts. Use the “CLI replay” label unless a matching preset exists.
4. Check the fixture and page together. The tests discover `fixtures/*.yaml`.

```bash
python -m resultseal replay fixtures/
python -m pytest tests/test_fixture_matrix.py tests/test_playground.py -rs
```

To try a playground change locally, run
`python -m http.server 8000 --bind 127.0.0.1 --directory docs` and open
[the local page](http://127.0.0.1:8000/). Keep JSON behavior in
`docs/playground.js` consistent with the Python engine.

## Other ways to contribute

- **Examples** — Fix an unclear instruction or add a contract recipe. Keep
  Python snippets in the README runnable in order from an empty directory.
- **Frameworks** — Follow [the examples](examples/). Use `resultseal.seal`,
  import the optional framework inside a factory and test the guard in
  `tests/test_examples.py`. Try the integration with the framework installed
  and report the version and result. The [framework workflow](.github/workflows/examples.yml)
  runs each example with its own dependencies on Python 3.12. Include a
  new framework there if its example can run without a model or API key.
- **Adapters** — Preserve source and target information. Read the
  [adapter reference](docs/specs/ADAPTERS.md) before changing an input shape.
- **Hooks** — Follow the [plugin guide](plugins/resultseal/README.md). Cover
  both the response and the diagnostic event in `tests/test_agent_plugin.py`.

## Before opening a pull request

Keep the change focused. A bug fix should include a test or fixture that
fails on the original behavior. Pure rules must give the same result for
the same input and clock. Keep I/O, credentials, model calls and network
access outside the rules. For a change to a public rule, reason code, schema
or adapter, update its reference and add a dated entry to the
[decision log](docs/decision-log.md).

```bash
python -m ruff check .
python -m mypy
python -m pytest -rs
```

Push your branch to your fork and open a pull request against
`sx4im/resultseal:master`. Link the issue, describe the before and after
behavior, and include the commands you ran and any skips. CI also builds
the package and tests a clean install.
