# What ResultSeal can verify

ResultSeal decides whether the supplied observation meets a contract. The
caller controls the contract, the reference clock and the code that collects
observations. Treat all three as trusted inputs to the decision.

## What the core enforces

- The package processes local values and files. It never fetches a URL,
  runs a tool, executes a contract or calls a model.
- JSON and restricted YAML documents reject duplicate keys. YAML anchors,
  aliases and unsupported tags are refused. The loader accepts a limited set
  of safe scalar and collection tags.
- Default limits per document are 131,072 bytes, 32 levels, 4,096 nodes
  including mapping keys, and 16,384 characters per string. Mapping inputs
  use the structural limits. Nested serialized documents retain default
  limits. These limits do not cap an entire directory of fixtures.
- The default contract output path restricts generated filenames to the
  contracts directory. User-supplied file arguments and explicit `--out`
  paths are the caller’s responsibility.
- Pure [promotion rules](PROMOTION_RULES.md) use the injected clock.
  Decision records omit raw payloads and headers. A fingerprint identifies
  record contents and provides no authentication or proof of origin.

## What the integration must verify

1. **Origin.** Populate source and target from the actual exchange. A caller
   that copies expected labels into an observation can hide a wrong target.
2. **Meaning.** Require populated fields and expected status values where
   appropriate. Check nested structures and domain rules separately.
   A final page alone cannot establish that all previous pages were read.
   Use an absence sentinel that cannot occur in unrelated values.
3. **Time and effects.** Preserve the original observation time. Require
   evidence for effect claims and independently verify each reference.
   A post-tool hook cannot undo an action.
4. **Confidentiality.** Keep secrets out of identifiers, references, fixture
   names, paths and error messages. `--redact` replaces explicitly named
   fields. It does not scan for secrets. Review reports before sharing.
5. **Execution environment.** Review hooks before enabling them. The optional
   [plugin](../../plugins/resultseal/README.md) runs outside the core. Its
   `uv` fallback can install a package from a registry. Preinstall the package
   for offline use. The hook reads at most 1 MiB of UTF-8 JSON plus one
   byte to detect overflow. This separate bound includes the host metadata
   and tool arguments. It blocks malformed JSON, ambiguous routing fields
   and oversized events before selecting a contract. Other well-formed
   events without a matching contract pass through.

Use the [security reporting process](../../SECURITY.md) for sensitive reports.
