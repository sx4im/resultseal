"""CLI contract tests: commands, exit codes, output stability, safety."""

from __future__ import annotations

import io
import json
import os
import runpy
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from resultseal import __version__
from resultseal.canonical import decision_fingerprint
from resultseal.cli import _build_parser, _color_verdict, main

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = REPO_ROOT / "fixtures"
EXAMPLES = REPO_ROOT / "examples"

CLOCK = "--now=2026-08-21T12:00:00Z"


def test_cli_arguments_have_help_text() -> None:
    parser = _build_parser()
    assert parser._subparsers is not None
    subparsers = parser._subparsers._group_actions[0]
    assert isinstance(subparsers.choices, dict)
    for command in subparsers.choices.values():
        for action in command._actions:
            if action.dest != "help":
                assert action.help


def test_check_help_mentions_unsafe_exit_code(capsys) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(SystemExit):
        _build_parser().parse_args(["check", "--help"])
    assert "3 unsafe input" in capsys.readouterr().out


def test_verdict_color_requires_tty(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    assert _color_verdict("sealed") == "sealed"
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    assert _color_verdict("sealed") == "\033[32msealed\033[0m"
    assert _color_verdict("MISMATCH") == "\033[31mMISMATCH\033[0m"


def test_check_reads_response_from_stdin(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    response_path = EXAMPLES / "mcp_result.json"
    contract_path = EXAMPLES / "customer_contract.json"
    assert main(["check", str(response_path), "--contract", str(contract_path), CLOCK]) == 0
    file_out = capsys.readouterr().out

    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(response_path.read_bytes())))
    assert main(["check", "-", "--contract", str(contract_path), CLOCK]) == 0
    stdin_out = capsys.readouterr().out
    assert stdin_out == file_out
    assert json.loads(stdin_out)["decision"] == "sealed"


def test_check_rejects_stdin_contract() -> None:
    assert main(["check", str(EXAMPLES / "mcp_result.json"), "--contract", "-"]) == 2
    assert main(["check", "-", "--contract", "-"]) == 2


def test_check_invalid_stdin_json(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"not json")))
    assert main(["check", "-", "--contract", str(EXAMPLES / "customer_contract.json")]) == 2


@pytest.mark.parametrize(
    "args",
    [
        ["check", "-", "--contract", str(EXAMPLES / "customer_contract.json"), CLOCK],
        ["init", "-", "--tool", "mcp__github__get_issue", "--stdout"],
    ],
    ids=["check", "init"],
)
def test_oversized_stdin_exits_three(
    args: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class BoundedBuffer:
        def __init__(self) -> None:
            self._done = False

        def read(self, n: int | None = None) -> bytes:
            assert n is not None and n > 0
            if self._done:
                return b""
            self._done = True
            return b"a" * n

    class FakeStdin:
        buffer = BoundedBuffer()

    monkeypatch.setattr(sys, "stdin", FakeStdin())
    assert main(args) == 3
    assert "LIMIT_EXCEEDED" in capsys.readouterr().err


def test_validate_does_not_read_stdin(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)
    data = (EXAMPLES / "minimal_contract.json").read_bytes()
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data)))
    assert main(["validate", "-"]) == 2


def test_no_color_disables_verdict_color(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setenv("NO_COLOR", "")
    assert _color_verdict("BLOCKED") == "BLOCKED"


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------- version --



def test_version_exits_zero(capsys) -> None:  # type: ignore[no-untyped-def]
    assert main(["version"]) == 0
    assert capsys.readouterr().out.strip() == __version__


def test_package_main_execution(capsys, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(sys, "argv", ["resultseal", "version"])
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_module("resultseal", run_name="__main__")
    assert exc_info.value.code == 0
    assert capsys.readouterr().out.strip() == __version__


def test_cli_uses_utf8_for_records_and_errors_on_legacy_pipes() -> None:
    source = "mcp://café-😀"
    observation = {
        "kind": "json",
        "source_ref": source,
        "target_ref": "customer:42",
        "body": {"customer_id": "42", "name": "Ada"},
    }
    command = [
        sys.executable, "-m", "resultseal", "check", "-",
        "--contract", str(EXAMPLES / "customer_contract.json"),
    ]
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    blocked = subprocess.run(
        command, input=json.dumps(observation).encode(), capture_output=True, env=env,
    )
    assert blocked.returncode == 1
    assert blocked.stderr == b""
    record = json.loads(blocked.stdout.decode("utf-8"))
    assert record["source_ref"] == source
    assert record["reason_codes"] == ["SOURCE_MISMATCH"]

    invalid = subprocess.run(
        [*command, "--now", source], input=b"", capture_output=True, env=env,
    )
    assert invalid.returncode == 2
    assert invalid.stdout == b""
    diagnostic = invalid.stderr.decode("utf-8")
    assert "INVALID_ARGUMENT" in diagnostic and source in diagnostic


def test_no_command_prints_usage_exit_2(capsys) -> None:  # type: ignore[no-untyped-def]
    assert main([]) == 2
    assert "usage" in capsys.readouterr().err.lower()



# --------------------------------------------------------------- validate --


def test_validate_contract_valid(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    path = write(tmp_path, "c.json", (EXAMPLES / "minimal_contract.json").read_text())
    assert main(["validate", str(path)]) == 0
    assert "valid" in capsys.readouterr().out


@pytest.mark.parametrize(
    "fixture_name", sorted(p.name for p in FIXTURES.glob("*.yaml"))
)
def test_validate_shipped_fixtures(fixture_name: str) -> None:
    assert main(["validate", str(FIXTURES / fixture_name)]) == 0


def test_validate_invalid_contract_exit_2(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = write(
        tmp_path,
        "bad.json",
        json.dumps({"schema_version": "1", "claim_type": "found", "bogus": True}),
    )
    assert main(["validate", str(path)]) == 2


def test_validate_unsafe_yaml_exit_3(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = write(tmp_path, "evil.yaml", "value: !!python/object/apply:os.system []\n")
    assert main(["validate", str(path)]) == 3


def test_validate_missing_file_exit_2(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert main(["validate", str(tmp_path / "nope.json")]) == 2


# ------------------------------------------------------------------ check --

SEALED_CONTRACT = {
    "schema_version": "1",
    "claim_type": "read_complete",
    "required_fields": ["customer_id"],
    "freshness": {"mode": "not_required"},
    "source_ref": "local://db",
    "target_ref": "customer:42",
}


def sealed_case(tmp_path: Path) -> tuple[Path, Path]:
    contract = write(tmp_path, "c.json", json.dumps(SEALED_CONTRACT))
    response = write(
        tmp_path,
        "r.json",
        json.dumps(
            {
                "kind": "json",
                "source_ref": "local://db",
                "target_ref": "customer:42",
                "body": {"customer_id": "42"},
            }
        ),
    )
    return response, contract


def test_check_sealed_exits_zero(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    response, contract = sealed_case(tmp_path)
    code = main(["check", str(response), "--contract", str(contract), CLOCK])
    assert code == 0
    record = json.loads(capsys.readouterr().out)
    assert record["decision"] == "sealed"


def test_check_blocked_exits_one(tmp_path) -> None:  # type: ignore[no-untyped-def]
    response, contract = sealed_case(tmp_path)
    bad = write(
        tmp_path,
        "partial.json",
        json.dumps({"kind": "json", "source_ref": "local://db",
                    "target_ref": "customer:42", "body": {}}),
    )
    assert main(["check", str(bad), "--contract", str(contract), CLOCK]) == 1


def test_check_invalid_invocation_exit_2(tmp_path) -> None:  # type: ignore[no-untyped-def]
    response, _ = sealed_case(tmp_path)
    missing_contract = write(tmp_path, "broken.json", "{not json")
    assert main(["check", str(response), "--contract", str(missing_contract), CLOCK]) == 2


def test_check_unsafe_response_exit_3(tmp_path) -> None:  # type: ignore[no-untyped-def]
    _, contract = sealed_case(tmp_path)
    unsafe = write(
        tmp_path,
        "unsafe.yaml",
        (
            "kind: yaml\nsource_ref: local://db\ntarget_ref: customer:42\n"
            "value: \"!!python/object/apply:os.system ['x']\"\n"
        ),
    )
    assert main(["check", str(unsafe), "--contract", str(contract), CLOCK]) == 3


def test_check_markdown_format(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    response, contract = sealed_case(tmp_path)
    code = main(
        ["check", str(response), "--contract", str(contract), CLOCK, "--format", "md"]
    )
    assert code == 0
    assert "## Decision" in capsys.readouterr().out


def test_check_markdown_redacts_identity_and_evidence(capsys: pytest.CaptureFixture[str]) -> None:
    args = [
        "check", str(EXAMPLES / "mcp_result.json"), "--contract",
        str(EXAMPLES / "customer_contract.json"), CLOCK, "--format", "md",
    ]
    for field in ("source_ref", "target_ref", "tool_name", "evidence_refs", "reason_codes"):
        args.extend(["--redact", field])
    assert main(args) == 0
    output = capsys.readouterr().out
    assert "tool=[REDACTED] source=[REDACTED] target=[REDACTED] evidence=[REDACTED]" in output
    assert "## Evidence\n[REDACTED]" in output
    assert "## Reason codes\n[REDACTED]" in output


@pytest.mark.parametrize("now", [
    "0001-01-01T00:00:00+01:00",
    "2026-08-21T24:00:00.000000Z",
    "20260821T2400",
    "2026-08-21T15:07:00+02:67",
    "2026-08-21T12:00:00.0000009Z",
    "2026-08-21T12:00:00+00:00:00.5",
])
def test_invalid_reference_clock_exits_two(now: str, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["replay", str(FIXTURES / "empty-result.yaml"), f"--now={now}"]
    assert main(args) == 2
    assert "INVALID_ARGUMENT" in capsys.readouterr().err


@pytest.mark.parametrize("now", ["12:00:00", "15:07:00+03:07", "08:53:00-0307"])
def test_check_clock_normalizes_to_utc(now: str, capsys: pytest.CaptureFixture[str]) -> None:
    args = [
        "check", str(EXAMPLES / "mcp_result.json"), "--contract",
        str(EXAMPLES / "customer_contract.json"), "--format", "md", f"--now=2026-08-21T{now}",
    ]
    assert main(args) == 0
    assert "2026-08-21T12:00:00Z" in capsys.readouterr().out


def test_check_redact(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    response, contract = sealed_case(tmp_path)
    main(
        [
            "check", str(response), "--contract", str(contract),
            CLOCK, "--redact", "source_ref",
        ]
    )
    assert "[REDACTED]" in capsys.readouterr().out


# ----------------------------------------------------------------- replay --


@pytest.mark.parametrize(
    ("name", "expected_code"),
    [
        ("empty-result.yaml", 0),
        ("explicit-not-found.yaml", 0),
        ("partial-response.yaml", 0),
        ("stale-response.yaml", 0),
        ("wrong-target.yaml", 0),
        ("unverified-write.yaml", 0),
        ("no-dispatch-success-claim.yaml", 0),
        ("complete-fresh-result.yaml", 0),
        ("malformed-json.yaml", 0),
    ],
)
def test_replay_matches_expectations(name: str, expected_code: int) -> None:
    assert main(["replay", str(FIXTURES / name), CLOCK]) == expected_code


def test_replay_rejection_fixture_matches_when_refused(capsys) -> None:  # type: ignore[no-untyped-def]
    assert main(["replay", str(FIXTURES / "unsafe-input.yaml"), CLOCK]) == 0
    assert "MATCH: unsafe-input -> rejected (UNSAFE_INPUT)" in capsys.readouterr().out


def test_replay_every_shipped_fixture_in_one_run(capsys) -> None:  # type: ignore[no-untyped-def]
    fixtures = sorted(FIXTURES.glob("*.yaml"))
    assert main(["replay", *map(str, fixtures), CLOCK]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == len(fixtures) + 1
    assert all(line.startswith("MATCH: ") for line in lines[:-1])
    assert lines[-1] == f"{len(fixtures)} fixtures: {len(fixtures)} matched, 0 mismatched"


def test_replay_directory_matches_shipped_fixtures(capsys) -> None:  # type: ignore[no-untyped-def]
    fixtures = sorted(FIXTURES.glob("*.yaml"))
    assert main(["replay", str(FIXTURES), CLOCK]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == len(fixtures) + 1
    assert all(line.startswith("MATCH: ") for line in lines[:-1])
    assert lines[-1] == f"{len(fixtures)} fixtures: {len(fixtures)} matched, 0 mismatched"


def test_replay_empty_directory_is_invalid(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert main(["replay", str(tmp_path), CLOCK]) == 2


def test_replay_directory_includes_uppercase_yaml(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = (FIXTURES / "empty-result.yaml").read_text(encoding="utf-8")
    write(tmp_path, "matching.yaml", raw)
    write(tmp_path, "mismatch.YML", raw.replace("decision: blocked", "decision: sealed"))
    assert main(["replay", str(tmp_path), CLOCK]) == 1
    assert "2 fixtures: 1 matched, 1 mismatched" in capsys.readouterr().out


def test_replay_unreadable_directory_is_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unreadable(path: Path) -> None:
        raise PermissionError(str(path))

    monkeypatch.setattr(Path, "iterdir", unreadable)
    assert main(["replay", str(tmp_path), CLOCK]) == 2
    assert "PARSE_FAILED" in capsys.readouterr().err


def test_replay_rejection_with_wrong_code_is_a_mismatch(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    raw = (FIXTURES / "unsafe-input.yaml").read_text(encoding="utf-8").replace(
        "- UNSAFE_INPUT", "- PARSE_FAILED"
    )
    assert main(["replay", str(write(tmp_path, "wrong-code.yaml", raw)), CLOCK]) == 1
    assert "MISMATCH" in capsys.readouterr().out


def test_replay_rejection_json_names_the_code(capsys) -> None:  # type: ignore[no-untyped-def]
    args = ["replay", str(FIXTURES / "unsafe-input.yaml"), CLOCK, "--format", "json"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out) == {
        "decision": "rejected",
        "fixture": "unsafe-input",
        "reason_codes": ["UNSAFE_INPUT"],
    }


def test_replay_rejection_json_respects_redaction(capsys: pytest.CaptureFixture[str]) -> None:
    args = ["replay", str(FIXTURES / "unsafe-input.yaml"), CLOCK, "--format", "json"]
    assert main([*args, "--redact", "fixture", "--redact", "reason_codes"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "decision": "rejected",
        "fixture": "[REDACTED]",
        "reason_codes": "[REDACTED]",
    }


@pytest.mark.parametrize("with_contract", [False, True])
def test_replay_prepared_rejection_is_mismatch_and_continues(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], with_contract: bool
) -> None:
    fixture: dict[str, object] = {
        "fixture_version": 1,
        "name": "prepares",
        "input": {"kind": "json", "source_ref": "local://db", "target_ref": "customer:42"},
        "expected": {"decision": "rejected"},
    }
    if with_contract:
        fixture["contract"] = SEALED_CONTRACT
    path = write(tmp_path, "prepares.json", json.dumps(fixture))
    args = ["replay", str(path), str(FIXTURES / "empty-result.yaml"), CLOCK]
    assert main(args) == 1
    output = capsys.readouterr().out
    assert "MISMATCH: prepares -> prepared" in output
    assert "2 fixtures: 1 matched, 1 mismatched" in output

    assert main([*args, "--format", "json"]) == 1
    first, second = map(json.loads, capsys.readouterr().out.splitlines())
    assert first == {"decision": None, "fixture": "prepares", "reason_codes": []}
    assert second["decision"] == "blocked"


def test_replay_rejected_input_with_contract_still_matches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = {
        "fixture_version": 1,
        "name": "refused",
        "input": {"kind": "http_json", "status_code": "oops"},
        "contract": SEALED_CONTRACT,
        "expected": {"decision": "rejected", "reason_codes": ["SCHEMA_INVALID"]},
    }
    path = write(tmp_path, "refused.json", json.dumps(fixture))
    assert main(["replay", str(path), CLOCK]) == 0
    assert "MATCH: refused -> rejected (SCHEMA_INVALID)" in capsys.readouterr().out


def test_rejection_does_not_satisfy_an_expected_truth_state(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = (FIXTURES / "unsafe-input.yaml").read_text(encoding="utf-8")
    raw = raw.replace("expected:", "expected:\n  truth_state: sealed")
    path = write(tmp_path, "truth.yaml", raw)
    assert main(["replay", str(path), CLOCK]) == 1
    assert "expected: sealed/rejected" in capsys.readouterr().out


def test_replay_unsafe_fixture_document_exits_three(tmp_path) -> None:  # type: ignore[no-untyped-def]
    raw = (FIXTURES / "empty-result.yaml").read_text(encoding="utf-8")
    path = write(tmp_path, "aliased.yaml", raw.replace("name: empty-result", "name: &n x"))
    assert main(["replay", str(path), CLOCK]) == 3


def test_replay_mismatch_exits_one(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    raw = (FIXTURES / "empty-result.yaml").read_text(encoding="utf-8").replace(
        "decision: blocked", "decision: sealed"
    )
    path = write(tmp_path, "tampered.yaml", raw)
    assert main(["replay", str(path), CLOCK]) == 1
    output = capsys.readouterr().out
    assert "MISMATCH" in output
    assert "1 fixtures: 0 matched, 1 mismatched" in output


def test_replay_json_deterministic_across_runs(capsys) -> None:  # type: ignore[no-untyped-def]
    args = ["replay", str(FIXTURES / "complete-fresh-result.yaml"), CLOCK, "--format", "json"]
    assert main(args) == 0
    first = capsys.readouterr().out
    assert main(args) == 0
    second = capsys.readouterr().out
    assert first == second != ""


def test_replay_json_has_no_summary_line(capsys) -> None:  # type: ignore[no-untyped-def]
    args = ["replay", str(FIXTURES / "complete-fresh-result.yaml"), CLOCK, "--format", "json"]
    assert main(args) == 0
    assert len(capsys.readouterr().out.splitlines()) == 1


def test_replay_redacted_json_fingerprint_matches_record(capsys) -> None:  # type: ignore[no-untyped-def]
    args = [
        "replay", str(FIXTURES / "complete-fresh-result.yaml"), CLOCK,
        "--format", "json", "--redact", "source_ref",
    ]
    assert main(args) == 0
    record = json.loads(capsys.readouterr().out)
    shown = record.pop("deterministic_fingerprint")
    assert record["source_ref"] == "[REDACTED]"
    assert decision_fingerprint(record) == shown


def test_check_still_rejects_junit_and_sarif_formats(tmp_path) -> None:  # type: ignore[no-untyped-def]
    response, contract = sealed_case(tmp_path)
    for fmt in ("junit", "sarif"):
        with pytest.raises(SystemExit) as exc_info:
            main(["check", str(response), "--contract", str(contract), CLOCK, "--format", fmt])
        assert exc_info.value.code == 2


def test_replay_junit_all_pass_and_deterministic(capsys) -> None:  # type: ignore[no-untyped-def]
    fixtures = sorted(FIXTURES.glob("*.yaml"))
    args = ["replay", str(FIXTURES), CLOCK, "--format", "junit"]
    assert main(args) == 0
    first = capsys.readouterr().out
    assert main(args) == 0
    second = capsys.readouterr().out
    assert first == second

    root = ET.fromstring(first)
    assert root.tag == "testsuites"
    assert root.attrib["tests"] == str(len(fixtures))
    assert root.attrib["failures"] == "0"
    assert root.attrib["errors"] == "0"
    suite = root.find("testsuite")
    assert suite is not None
    assert len(suite.findall("testcase")) == len(fixtures)
    assert suite.findall(".//failure") == []


@pytest.mark.parametrize(
    ("document", "exit_code", "error"),
    [
        ("fixture_version: 1\n", 2, "CONTRACT_INVALID"),
        ("fixture_version: 1\nname: &tag case\n", 3, "UNSAFE_INPUT"),
    ],
)
def test_junit_does_not_emit_a_partial_suite_on_invalid_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], document: str, exit_code: int, error: str
) -> None:
    invalid = write(tmp_path, "bad.yaml", document)
    valid = FIXTURES / "empty-result.yaml"
    assert main(["replay", str(valid), str(invalid), "--format", "junit"]) == exit_code
    captured = capsys.readouterr()
    assert captured.out == ""
    assert error in captured.err


def _mismatched_fixtures(tmp_path: Path) -> tuple[Path, Path]:
    tampered = write(
        tmp_path,
        "tampered.yaml",
        (FIXTURES / "empty-result.yaml")
        .read_text(encoding="utf-8")
        .replace("decision: blocked", "decision: sealed"),
    )
    wrong_rej = write(
        tmp_path,
        "wrong-rej.yaml",
        (FIXTURES / "unsafe-input.yaml")
        .read_text(encoding="utf-8")
        .replace("- UNSAFE_INPUT", "- PARSE_FAILED"),
    )
    return tampered, wrong_rej


def test_replay_junit_mismatch_and_rejection_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tampered, wrong_rej = _mismatched_fixtures(tmp_path)
    args = [
        "replay",
        str(FIXTURES / "complete-fresh-result.yaml"),
        str(tampered),
        str(wrong_rej),
        CLOCK,
        "--format",
        "junit",
    ]
    assert main(args) == 1
    out = capsys.readouterr().out
    root = ET.fromstring(out)
    assert root.attrib == {"name": "resultseal", "tests": "3", "failures": "2", "errors": "0"}
    cases = root.findall("./testsuite/testcase")
    assert len(cases) == 3
    assert cases[0].find("failure") is None
    f1 = cases[1].find("failure")
    assert f1 is not None
    assert f1.attrib["type"] == "MISMATCH"
    assert "EMPTY_WITHOUT_NOT_FOUND_SENTINEL" in (f1.text or "")
    assert "fingerprint: sha256:" in (f1.text or "")
    f2 = cases[2].find("failure")
    assert f2 is not None
    assert "UNSAFE_INPUT" in (f2.text or "")
    assert "fingerprint:" not in (f2.text or "")


def test_replay_sarif_all_pass_and_deterministic(capsys) -> None:  # type: ignore[no-untyped-def]
    args = ["replay", str(FIXTURES), CLOCK, "--format", "sarif"]
    assert main(args) == 0
    first = capsys.readouterr().out
    assert main(args) == 0
    second = capsys.readouterr().out
    assert first == second

    doc = json.loads(first)
    assert doc["$schema"] == "https://json.schemastore.org/sarif-2.1.0.json"
    assert doc["version"] == "2.1.0"
    [run] = doc["runs"]
    assert run["tool"]["driver"]["name"] == "ResultSeal"
    assert run["tool"]["driver"]["version"] == __version__
    assert run["tool"]["driver"]["rules"] == []
    assert run["results"] == []


def test_replay_sarif_mismatch_and_rejection_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tampered, wrong_rej = _mismatched_fixtures(tmp_path)
    args = [
        "replay",
        str(FIXTURES / "complete-fresh-result.yaml"),
        str(tampered),
        str(wrong_rej),
        CLOCK,
        "--format",
        "sarif",
    ]
    assert main(args) == 1
    out = capsys.readouterr().out
    [run] = json.loads(out)["runs"]
    assert len(run["results"]) == 2
    r0, r1 = run["results"]
    assert r0["ruleId"] == "EMPTY_WITHOUT_NOT_FOUND_SENTINEL"
    assert r0["level"] == "error"
    assert r0["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == tampered.as_posix()
    assert r0["properties"]["fixture"] == "empty-result"
    assert str(r0["properties"]["deterministic_fingerprint"]).startswith("sha256:")
    assert r1["ruleId"] == "UNSAFE_INPUT"
    assert r1["properties"]["fixture"] == "unsafe-input"
    assert r1["properties"]["deterministic_fingerprint"] is None


# ------------------------------------------------------------------- init --


def test_init_help_mentions_exit_codes(capsys) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(SystemExit):
        _build_parser().parse_args(["init", "--help"])
    out = capsys.readouterr().out
    assert "0 created or printed" in out
    assert "2 invalid" in out
    assert "3 unsafe input" in out


def test_init_list_templates(capsys) -> None:  # type: ignore[no-untyped-def]
    assert main(["init", "--list-templates"]) == 0
    out = capsys.readouterr().out
    for name in ("github-issue", "github-pr", "http-json", "not-found", "postgres-query"):
        assert name in out


def test_init_template_writes_default_path_and_validates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["init", "--template", "github-issue"]) == 0
    capsys.readouterr()

    written = tmp_path / ".resultseal" / "contracts" / "mcp__github__get_issue.json"
    assert written.is_file()
    doc = json.loads(written.read_text(encoding="utf-8"))
    assert doc["required_fields"] == ["number", "title", "state"]
    assert main(["validate", str(written)]) == 0

    # Refuses to overwrite without --force.
    assert main(["init", "--template", "github-issue"]) == 2
    assert main(["init", "--template", "github-issue", "--force"]) == 0


def test_init_template_stdout_writes_no_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["init", "--template", "not-found", "--stdout"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["claim_type"] == "not_found"
    assert doc["not_found_sentinel"] == "NOT_FOUND"
    assert not (tmp_path / ".resultseal").exists()


def test_init_infers_from_samples_and_roundtrips_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    contract_path = tmp_path / "mcp_customer.json"
    sample_path = EXAMPLES / "mcp_result.json"
    assert main(["init", str(sample_path), "--out", str(contract_path)]) == 0
    assert main(["validate", str(contract_path)]) == 0
    capsys.readouterr()
    assert main(["check", str(sample_path), "--contract", str(contract_path), CLOCK]) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "sealed"


def test_init_infers_intersection_across_json_and_yaml_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    s1 = write(tmp_path, "s1.json", json.dumps({"id": 1, "name": "Ada", "extra": True}))
    s2 = write(tmp_path, "s2.yaml", "id: 2\nname: Grace\nother: 9\n")
    assert main(["init", str(s1), str(s2), "--tool", "mcp__crm__get_customer"]) == 0
    capsys.readouterr()
    written = tmp_path / ".resultseal" / "contracts" / "mcp__crm__get_customer.json"
    doc = json.loads(written.read_text(encoding="utf-8"))
    assert doc["required_fields"] == ["id", "name"]
    assert doc["source_ref"] == "mcp://crm"
    assert doc["target_ref"] == "crm:get_customer"


def test_init_reads_single_stdin_sample_and_rejects_duplicate_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = json.dumps({"number": 7, "title": "Fix"}).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(payload)))
    assert main(["init", "-", "--tool", "mcp__github__get_issue", "--stdout"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["required_fields"] == ["number", "title"]

    assert main(["init", "-", "-", "--tool", "mcp__github__get_issue", "--stdout"]) == 2
    assert "INVALID_ARGUMENT" in capsys.readouterr().err


def test_init_unsafe_inputs_exit_three(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)
    assert main(["init", "--template", "github-issue", "--tool", "../escape"]) == 3

    evil_yaml = write(tmp_path, "evil.yaml", "id: !!python/object/apply:os.system ['x']\n")
    assert main(["init", str(evil_yaml), "--tool", "mcp__x__y", "--stdout"]) == 3


def test_init_invalid_invocations_and_refused_samples_exit_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    sample = write(tmp_path, "s.json", json.dumps({"id": 1}))
    empty = write(tmp_path, "empty.json", json.dumps({}))
    errored = write(
        tmp_path, "err.json", json.dumps({"isError": True, "structuredContent": {"id": 1}})
    )

    assert main(["init"]) == 2
    assert main(["init", "--template", "unknown", "--stdout"]) == 2
    assert main(["init", "--template", "github-issue", str(sample)]) == 2
    assert main(["init", "--template", "github-issue", "--out", "a.json", "--stdout"]) == 2
    assert main(["init", "--template", "github-issue", "--out", "-"]) == 2
    assert main(["init", "--list-templates", "--template", "github-issue"]) == 2
    assert main(["init", "--template", "github-issue", "--claim-type", "bogus", "--stdout"]) == 2
    assert main(["init", str(sample)]) == 2  # bare sample without --tool/--out/--stdout
    assert main(["init", str(empty), "--tool", "mcp__a__b", "--stdout"]) == 2
    assert main(["init", str(errored), "--tool", "mcp__a__b", "--stdout"]) == 2
