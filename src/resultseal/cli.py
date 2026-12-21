"""ResultSeal command-line interface.

Commands and stable exit codes (CLI_CONTRACT.md):

- ``resultseal version``                                  -> always 0
- ``resultseal validate PATH``                            -> 0 valid / 2 invalid / 3 unsafe
- ``resultseal init [SAMPLES ...]``                       -> 0 created or printed /
                                                            2 invalid / 3 unsafe
- ``resultseal check RESPONSE --contract C``              -> 0 sealed / 1 blocked-or-unknown /
                                                            2 invalid invocation / 3 unsafe
- ``resultseal replay FIXTURE [FIXTURE ...]``             -> 0 expectations met / 1 mismatch /
                                                            2 invalid fixture / 3 unsafe

Errors print as ``resultseal: CODE: message`` on stderr and are never
swallowed. The CLI accepts data only — no expressions, URLs, imports, or
shell fragments. Markdown can show the reference clock. Decision records
and CI reports omit it.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, datetime
from io import TextIOWrapper
from pathlib import Path

from resultseal import __version__
from resultseal.contracts import load_contract_file
from resultseal.errors import (
    InvalidArgumentError,
    ParseFailedError,
    ResultSealError,
    SchemaInvalidError,
)
from resultseal.fixtures import FixtureBundle, expectation_matches, load_fixture_file
from resultseal.limits import Limits
from resultseal.models import Contract, Decision, JsonValue
from resultseal.normalize import Normalization, normalize
from resultseal.report import (
    ReplayOutcome,
    build_record,
    redact_record,
    render_json,
    render_junit,
    render_markdown,
    render_sarif,
    with_fingerprint,
)
from resultseal.rules import Evaluation, ReferenceClock, evaluate, format_clock, parse_iso_datetime
from resultseal.safeio import load_json, load_yaml, read_bounded
from resultseal.scaffold import (
    default_contract_path,
    get_template,
    infer_contract,
    infer_tool_name,
    list_templates,
    render_template,
    write_contract_file,
)

EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_INVALID = 2
EXIT_UNSAFE = 3

_LIMITS = Limits()

_GREEN = "\033[32m"
_RED = "\033[31m"
_RESET = "\033[0m"


def _color_verdict(verdict: str) -> str:
    """Highlight verdicts only on an interactive, color-enabled stdout."""
    if "NO_COLOR" in os.environ or not sys.stdout.isatty():
        return verdict
    color = _GREEN if verdict in {"sealed", "MATCH"} else _RED
    return f"{color}{verdict}{_RESET}"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="resultseal",
        description="Deterministic observation-integrity checks for tool results.",
    )
    parser.add_argument("--version", action="version", version=f"resultseal {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    version_parser = subparsers.add_parser("version", help="Print the package version.")
    version_parser.set_defaults(func=_run_version)

    validate_parser = subparsers.add_parser(
        "validate", help="Validate contract or fixture documents.",
        epilog="Exit codes: 0 valid, 2 invalid input, 3 unsafe input.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    validate_parser.add_argument("path", type=str, help="Contract or fixture file to validate.")
    validate_parser.set_defaults(func=_run_validate)

    check_parser = subparsers.add_parser(
        "check", help="Normalize and evaluate one response against a contract.",
        epilog="Exit codes: 0 sealed, 1 blocked/unknown, 2 invalid invocation, 3 unsafe input.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    check_parser.add_argument(
        "response",
        type=str,
        help="Response file (JSON or YAML) to evaluate, or '-' for JSON on stdin.",
    )
    check_parser.add_argument(
        "--contract", required=True, type=str, help="Contract file (JSON or YAML)."
    )
    _add_common_flags(check_parser, default_format="json")
    check_parser.set_defaults(func=_run_check)

    init_parser = subparsers.add_parser(
        "init",
        help="Scaffold a contract from a starter template or sample response(s).",
        epilog="Exit codes: 0 created or printed, 2 invalid input or invocation, 3 unsafe input.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    init_parser.add_argument(
        "samples",
        nargs="*",
        type=str,
        help="Sample response file(s) (JSON or YAML), or '-' for JSON on stdin.",
    )
    init_parser.add_argument(
        "--tool",
        type=str,
        default=None,
        help="Tool name for the contract (names .resultseal/contracts/<tool>.json).",
    )
    init_parser.add_argument(
        "--template",
        type=str,
        default=None,
        help="Starter template name (see --list-templates).",
    )
    init_parser.add_argument(
        "--list-templates",
        action="store_true",
        default=False,
        help="List built-in starter templates and exit.",
    )
    init_parser.add_argument(
        "--claim-type",
        type=str,
        default=None,
        help=(
            "Claim type for the contract: found, not_found, read_complete, "
            "effect_observed, or task_complete."
        ),
    )
    init_parser.add_argument(
        "--source-ref",
        type=str,
        default=None,
        help="Override the contract source_ref.",
    )
    init_parser.add_argument(
        "--target-ref",
        type=str,
        default=None,
        help="Override the contract target_ref.",
    )
    init_parser.add_argument(
        "--not-found-sentinel",
        type=str,
        default=None,
        help="Explicit not-found sentinel string for the contract.",
    )
    init_parser.add_argument(
        "--out",
        type=str,
        default=None,
        help="Write contract JSON to PATH instead of .resultseal/contracts/<tool>.json.",
    )
    init_parser.add_argument(
        "--stdout",
        action="store_true",
        default=False,
        help="Print contract JSON to stdout instead of writing a file.",
    )
    init_parser.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Overwrite an existing contract file.",
    )
    init_parser.set_defaults(func=_run_init)

    replay_parser = subparsers.add_parser(
        "replay",
        help="Replay deterministic fixture(s) against their expectations.",
        epilog=(
            "Exit codes: 0 every expectation matched, 1 mismatch, "
            "2 invalid fixture, 3 unsafe fixture."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    replay_parser.add_argument(
        "fixtures", nargs="+", type=str, help="Fixture files or directories to replay."
    )
    _add_common_flags(
        replay_parser,
        default_format="md",
        format_choices=("json", "md", "junit", "sarif"),
    )
    replay_parser.set_defaults(func=_run_replay)

    return parser


def _add_common_flags(
    parser: argparse.ArgumentParser,
    *,
    default_format: str,
    format_choices: tuple[str, ...] = ("json", "md"),
) -> None:
    parser.add_argument(
        "--format", choices=format_choices, default=default_format,
        help="Output format (default: %(default)s).",
    )
    parser.add_argument("--now", type=str, default=None, help="ISO-8601 reference clock.")
    parser.add_argument(
        "--redact",
        action="append",
        default=[],
        metavar="FIELD",
        help="Redact FIELD from output before fingerprinting; may be repeated.",
    )


def main(argv: list[str] | None = None) -> int:
    # A Windows pipe can default to a legacy code page. Keep CLI records and
    # diagnostics in UTF-8 without changing a caller's redirected text streams.
    if argv is None:
        for stream in (sys.stdout, sys.stderr):
            if isinstance(stream, TextIOWrapper) and stream in (sys.__stdout__, sys.__stderr__):
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = _build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is None:
        parser.print_usage(sys.stderr)
        return EXIT_INVALID
    try:
        return int(args.func(args))
    except ResultSealError as exc:
        print(f"resultseal: {exc}", file=sys.stderr)
        return exc.exit_code


def _run_version(_args: argparse.Namespace) -> int:
    print(__version__)
    return EXIT_OK


def _parse_now(raw: str | None) -> ReferenceClock:
    if raw is None:
        return ReferenceClock(now=datetime.now(UTC))
    try:
        parsed = parse_iso_datetime(raw.strip())
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return ReferenceClock(now=parsed.astimezone(UTC))
    except (ValueError, OverflowError) as exc:
        raise InvalidArgumentError(
            "--now must be an ISO-8601 timestamp representable in UTC", detail=raw
        ) from exc


def _read_document(path_text: str) -> tuple[Path, object]:
    path = Path(path_text)
    try:
        data = read_bounded(path, _LIMITS)
    except OSError as exc:
        raise ParseFailedError("file could not be read", detail=str(exc)[:120]) from exc
    if path.suffix.lower() in (".yaml", ".yml"):
        return path, load_yaml(data, _LIMITS)
    return path, load_json(data, _LIMITS)


def _read_bounded_stdin(max_bytes: int) -> bytes:
    """Read at most ``max_bytes + 1`` bytes so size limits trip without OOM."""
    try:
        stream = sys.stdin.buffer
    except AttributeError as exc:
        raise ParseFailedError("stdin must provide a binary buffer") from exc
    chunks: list[bytes] = []
    remaining = max_bytes + 1
    while remaining > 0:
        try:
            chunk = stream.read(remaining)
        except OSError as exc:
            raise ParseFailedError("stdin could not be read", detail=str(exc)[:120]) from exc
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _read_input_document(path_text: str) -> object:
    if path_text == "-":
        return load_json(_read_bounded_stdin(_LIMITS.max_file_bytes), _LIMITS)
    _, doc = _read_document(path_text)
    return doc


def _validate_document(path: Path, doc: object) -> str:
    if not isinstance(doc, dict):
        raise SchemaInvalidError("document must be an object")
    if "fixture_version" in doc:
        load_fixture_file(path, _LIMITS)
        return "fixture"
    if "schema_version" in doc and "claim_type" in doc:
        load_contract_file(path, _LIMITS)
        return "contract"
    raise SchemaInvalidError(
        "unrecognized document", detail="expected a fixture or contract object"
    )


def _run_validate(args: argparse.Namespace) -> int:
    path, doc = _read_document(args.path)
    kind = _validate_document(path, doc)
    print(f"{args.path}: valid ({kind})")
    return EXIT_OK


def _load_contract(path_text: str) -> Contract:
    if path_text == "-":
        raise InvalidArgumentError("--contract does not accept stdin")
    return load_contract_file(Path(path_text), _LIMITS)


def _normalize_and_evaluate(
    raw: dict[str, JsonValue], contract: Contract, clock: ReferenceClock
) -> tuple[Normalization, Evaluation]:
    normalization = normalize(raw, clock)
    evaluation = evaluate(normalization.envelope, normalization.payload, contract, clock)
    return normalization, evaluation


def _stamped_record(
    evaluation: Evaluation,
    normalization: Normalization,
    contract: Contract,
    redactions: list[str],
) -> dict[str, JsonValue]:
    """Build, redact, then fingerprint — the one record pipeline for emitters."""
    record = build_record(
        evaluation, normalization.envelope, contract, resultseal_version=__version__
    )
    if redactions:
        record = redact_record(record, redactions)
    return with_fingerprint(record)


def _emit(
    fmt: str,
    normalization: Normalization,
    evaluation: Evaluation,
    contract: Contract,
    clock: ReferenceClock,
    redactions: list[str],
) -> None:
    stamped = _stamped_record(evaluation, normalization, contract, redactions)
    if fmt == "json":
        print(render_json(stamped))
        return
    env = normalization.envelope
    # Markdown also shows identity fields outside the fingerprinted record.
    identity = redact_record(
        {"tool_name": env.tool_name, "target_ref": env.target_ref}, redactions
    )
    report = render_markdown(
        stamped,
        input_summary=(
            f"tool={identity['tool_name']} source={stamped['source_ref']} "
            f"target={identity['target_ref']} evidence={stamped['evidence_refs']}"
        ),
        normalized_state=(
            f"transport={env.transport_state.value} "
            f"observed={env.truth_state.value}"
        ),
        clock_note=format_clock(clock.now),
    )
    verdict = evaluation.decision.value
    print(report.replace(f"\n{verdict} (", f"\n{_color_verdict(verdict)} (", 1))


def _run_check(args: argparse.Namespace) -> int:
    contract = _load_contract(args.contract)
    clock = _parse_now(args.now)
    doc = _read_input_document(args.response)
    if not isinstance(doc, dict):
        raise SchemaInvalidError("response document must be an object")
    normalization, evaluation = _normalize_and_evaluate(doc, contract, clock)
    _emit(args.format, normalization, evaluation, contract, clock, args.redact)
    return EXIT_OK if evaluation.decision is Decision.SEALED else EXIT_BLOCKED


def _run_init(args: argparse.Namespace) -> int:
    if args.list_templates:
        if args.template or args.samples or args.out or args.stdout:
            raise InvalidArgumentError(
                "--list-templates cannot be combined with --template, samples, --out, or --stdout"
            )
        for name in list_templates():
            spec = get_template(name)
            print(f"{spec.name:<16} {spec.claim_type:<14} {spec.default_tool}")
        return EXIT_OK

    if args.out is not None and args.stdout:
        raise InvalidArgumentError("--out and --stdout cannot be used together")
    if args.out == "-":
        raise InvalidArgumentError("--out does not accept '-'; use --stdout instead")
    if args.template is not None and args.samples:
        raise InvalidArgumentError("--template cannot be combined with sample files")
    if args.template is None and not args.samples:
        raise InvalidArgumentError("provide --template NAME or one or more sample files")

    loaded_samples: list[object] = []
    default_tool: str | None = None
    if args.template is not None:
        spec = get_template(args.template)
        contract_text = render_template(
            args.template,
            tool_name=args.tool,
            claim_type=args.claim_type,
            source_ref=args.source_ref,
            target_ref=args.target_ref,
            not_found_sentinel=args.not_found_sentinel,
        )
        default_tool = spec.default_tool
    else:
        if args.samples.count("-") > 1:
            raise InvalidArgumentError("stdin '-' may be specified at most once")
        loaded_samples = [_read_input_document(sample) for sample in args.samples]
        contract_text = infer_contract(
            loaded_samples,
            tool_name=args.tool,
            claim_type=args.claim_type if args.claim_type is not None else "found",
            source_ref=args.source_ref,
            target_ref=args.target_ref,
            not_found_sentinel=args.not_found_sentinel,
        )

    if args.stdout:
        sys.stdout.write(contract_text)
        return EXIT_OK

    if args.out is not None:
        out_path = Path(args.out)
    else:
        resolved_tool = args.tool or default_tool or infer_tool_name(loaded_samples)
        if resolved_tool is None:
            raise InvalidArgumentError(
                "cannot determine contract filename without a tool name; "
                "pass --tool, --out, or --stdout"
            )
        out_path = default_contract_path(resolved_tool)

    write_contract_file(out_path, contract_text, force=args.force)
    print(f"wrote {out_path}")
    return EXIT_OK


def _replay_one(
    path_text: str, fmt: str, clock: ReferenceClock, redactions: list[str]
) -> ReplayOutcome:
    """Replay one fixture and return its structured outcome."""
    bundle = load_fixture_file(Path(path_text), _LIMITS)
    if not bundle.requires_contract():
        return _replay_rejection(bundle, path_text, fmt, clock, redactions)
    contract = bundle.contract
    if contract is None:
        raise SchemaInvalidError(
            "fixture has no embedded contract and cannot be replayed",
            detail=path_text,
        )
    raw = dict(bundle.raw_input)
    normalization, evaluation = _normalize_and_evaluate(raw, contract, clock)

    expectation = bundle.expected
    matched = expectation_matches(expectation, evaluation)
    stamped = _stamped_record(evaluation, normalization, contract, redactions)
    fingerprint = str(stamped["deterministic_fingerprint"])

    if fmt == "json":
        print(render_json(stamped))
    elif fmt == "md":
        verdict = "MATCH" if matched else "MISMATCH"
        print(
            f"{_color_verdict(verdict)}: {bundle.name} -> "
            f"{evaluation.truth_state.value}/{evaluation.decision.value}"
        )
        if not matched:
            print(
                f"  expected: {expectation.truth_state.value if expectation.truth_state else '*'}"
                f"/{expectation.decision_literal}"
                f" codes={list(expectation.reason_codes)}"
            )
            print(
                f"  actual:   {evaluation.truth_state.value}"
                f"/{evaluation.decision.value}"
                f" codes={list(evaluation.reason_codes)}"
            )
    expected_truth = expectation.truth_state.value if expectation.truth_state else "*"
    expected_str = f"{expected_truth}/{expectation.decision_literal}"
    if expectation.reason_codes:
        expected_str = f"{expected_str} ({', '.join(expectation.reason_codes)})"
    actual_str = f"{evaluation.truth_state.value}/{evaluation.decision.value}"
    if evaluation.reason_codes:
        actual_str = f"{actual_str} ({', '.join(evaluation.reason_codes)})"
    return ReplayOutcome(
        fixture=bundle.name,
        path=path_text,
        matched=matched,
        expected=expected_str,
        actual=actual_str,
        reason_codes=evaluation.reason_codes,
        fingerprint=fingerprint,
    )


def _replay_rejection(
    bundle: FixtureBundle, path_text: str, fmt: str, clock: ReferenceClock, redactions: list[str]
) -> ReplayOutcome:
    """A ``rejected`` fixture matches when input preparation refuses it.

    The refusal (e.g. a nested YAML payload carrying an unsafe tag) is the
    expected outcome, so it is reported like any other result instead of
    aborting the run. Expected reason codes match the raised code or any
    code it specializes (``LIMIT_EXCEEDED`` satisfies ``UNSAFE_INPUT``).
    """
    expected_truth = bundle.expected.truth_state
    expected_codes = bundle.expected.reason_codes
    expected = f"rejected ({', '.join(expected_codes)})" if expected_codes else "rejected"
    if expected_truth is not None:
        expected = f"{expected_truth.value}/{expected}"
    codes: tuple[str, ...]
    try:
        normalize(dict(bundle.raw_input), clock)
    except ResultSealError as exc:
        lineage = {
            cls.code for cls in type(exc).__mro__ if issubclass(cls, ResultSealError)
        }
        # Preparation failure produces no truth state, even when the codes match.
        matched = expected_truth is None and all(code in lineage for code in expected_codes)
        codes = (exc.code,)
        actual = f"rejected ({exc.code})"
    else:
        # The fixture tests preparation only. No evaluation has occurred.
        matched = False
        codes = ()
        actual = "prepared"

    if fmt == "json":
        record: dict[str, JsonValue] = {
            "decision": "rejected" if codes else None,
            "fixture": bundle.name,
            "reason_codes": list(codes),
        }
        print(render_json(redact_record(record, redactions)))
    elif fmt == "md":
        verdict = "MATCH" if matched else "MISMATCH"
        print(f"{_color_verdict(verdict)}: {bundle.name} -> {actual}")
        if not matched:
            print(f"  expected: {expected}")
    return ReplayOutcome(
        fixture=bundle.name,
        path=path_text,
        matched=matched,
        expected=expected,
        actual=actual,
        reason_codes=codes,
    )


def _fixture_paths(fixture: str) -> list[str]:
    path = Path(fixture)
    try:
        if not path.is_dir():
            return [fixture]
        children = sorted(
            str(child) for child in path.iterdir()
            if child.suffix.lower() in {".yaml", ".yml"} and child.is_file()
        )
    except OSError as exc:
        raise ParseFailedError("fixture path could not be read", detail=str(exc)[:120]) from exc
    if not children:
        raise InvalidArgumentError("fixture directory contains no YAML files", detail=fixture)
    return children


def _run_replay(args: argparse.Namespace) -> int:
    clock = _parse_now(args.now)
    outcomes = [
        _replay_one(fixture_path, args.format, clock, args.redact)
        for fixture in args.fixtures
        for fixture_path in _fixture_paths(fixture)
    ]
    matched_count = sum(1 for outcome in outcomes if outcome.matched)
    total = len(outcomes)
    if args.format == "junit":
        print(render_junit(outcomes))
    elif args.format == "sarif":
        print(render_sarif(outcomes, resultseal_version=__version__))
    elif args.format == "md":
        print(
            f"{total} fixtures: {matched_count} matched, "
            f"{total - matched_count} mismatched"
        )
    return EXIT_OK if matched_count == total else EXIT_BLOCKED


if __name__ == "__main__":
    sys.exit(main())

