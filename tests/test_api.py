"""Public high-level API: check / seal / load_contract agree with the CLI pipeline."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time
from pathlib import Path

import pytest

import resultseal
from resultseal import BlockedObservation, Decision, TruthState
from resultseal.cli import main
from resultseal.errors import (
    ContractInvalidError,
    InvalidArgumentError,
    LimitExceededError,
    ParseFailedError,
    ResultSealError,
    SchemaInvalidError,
)
from resultseal.fixtures import expectation_matches, load_fixture_file
from resultseal.limits import Limits
from resultseal.report import render_json
from resultseal.rules import Evaluation

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = REPO_ROOT / "examples"
FIXTURES = REPO_ROOT / "fixtures"
NOW = datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC)

CONTRACT = resultseal.load_contract(EXAMPLES / "customer_contract.json")


def _customer(body: object) -> dict[str, object]:
    return {
        "kind": "json",
        "source_ref": "mcp://crm-server",
        "target_ref": "customer:42",
        "body": body,
    }


def test_seal_returns_the_verified_payload() -> None:
    record = {"customer_id": "42", "name": "Ada"}
    assert resultseal.seal(_customer(record), CONTRACT, now=NOW) == record


def test_example_contract_checks_the_returned_id_even_when_the_label_matches() -> None:
    wrong = {"customer_id": "7", "name": "Bea"}
    result = resultseal.check(_customer(wrong), CONTRACT, now=NOW)
    assert result.reason_codes == ("REQUIRED_VALUE_MISMATCH",)


@pytest.mark.parametrize("kind", ["json", "http_json"])
def test_parse_json_body_checks_large_documents_per_field(kind: str) -> None:
    history = [{"id": str(i), "note": "x" * 200} for i in range(90)]
    customer = {"customer_id": "42", "name": "Ada", "history": history}
    text = json.dumps(customer)
    raw = _customer(text)
    if kind == "http_json":
        raw.update(kind=kind, status_code=200)
    with pytest.raises(LimitExceededError):
        resultseal.check(raw, CONTRACT, now=NOW)

    expected = resultseal.check({**raw, "body": customer}, CONTRACT, now=NOW)
    for data in (text, text.encode("utf-8")):
        parsed = resultseal.parse_json_body(data)
        result = resultseal.check({**raw, "body": parsed}, CONTRACT, now=NOW)
        assert result.sealed and result.payload == customer
        assert result.record() == expected.record()


def test_parsing_empty_json_does_not_seal_it() -> None:
    body = resultseal.parse_json_body(b"[]")
    result = resultseal.check(_customer(body), CONTRACT, now=NOW)
    assert result.reason_codes == ("EMPTY_WITHOUT_NOT_FOUND_SENTINEL",)


@pytest.mark.parametrize("data", ["null", "false", "42", '"{}"', '"plain text"'])
def test_parse_json_body_rejects_scalars(data: str) -> None:
    with pytest.raises(SchemaInvalidError):
        resultseal.parse_json_body(data)


def test_parse_json_body_rejects_non_text_inputs() -> None:
    with pytest.raises(SchemaInvalidError):
        resultseal.parse_json_body({})  # type: ignore[arg-type]


@pytest.mark.parametrize("data", ["{broken", b'{"x":1,"x":2}', "[NaN]", b"\xff"])
def test_parse_json_body_rejects_malformed_documents(data: str | bytes) -> None:
    with pytest.raises(ParseFailedError):
        resultseal.parse_json_body(data)


def test_parse_json_body_bounds_text_before_and_after_encoding() -> None:
    with pytest.raises(SchemaInvalidError):
        resultseal.parse_json_body('["\ud800"]')
    with pytest.raises(LimitExceededError):
        resultseal.parse_json_body('["\ud800"]', limits=Limits(max_file_bytes=4))
    with pytest.raises(LimitExceededError):
        resultseal.parse_json_body('["é"]', limits=Limits(max_file_bytes=5))
    assert resultseal.parse_json_body('["é"]', limits=Limits(max_file_bytes=6)) == ["é"]


@pytest.mark.parametrize(
    ("data", "limits"),
    [
        (b"[0]", Limits(max_file_bytes=2)),
        ('{"long":1}', Limits(max_string_chars=3)),
        ('["long"]', Limits(max_string_chars=3)),
        ("[[0]]", Limits(max_depth=2)),
        ("[0,1]", Limits(max_nodes=2)),
    ],
)
def test_parse_json_body_honors_custom_limits(data: str | bytes, limits: Limits) -> None:
    with pytest.raises(LimitExceededError):
        resultseal.parse_json_body(data, limits=limits)


def _yaml_customer(value: str) -> dict[str, object]:
    return {
        "kind": "yaml",
        "source_ref": "mcp://crm-server",
        "target_ref": "customer:42",
        "value": value,
    }


def test_seal_returns_json_ready_yaml_dates_and_offsets() -> None:
    raw = _yaml_customer(
        'customer_id: "42"\nname: Ada\n'
        "visits:\n"
        "  - day: 2026-01-01\n"
        "    seen: 2026-01-01T12:30:00+05:30\n"
        "    local: 2026-01-01 12:30:00\n"
    )
    payload = resultseal.seal(raw, CONTRACT, now=NOW)
    assert json.loads(json.dumps(payload))["visits"] == [
        {
            "day": "2026-01-01",
            "seen": "2026-01-01T12:30:00+05:30",
            "local": "2026-01-01T12:30:00",
        }
    ]


def test_check_serializes_python_temporal_values_without_mutating_input() -> None:
    original = [NOW.date(), NOW, time(12, 30), -0.0]
    result = resultseal.check(_customer({"events": original}), CONTRACT, now=NOW)
    assert result.reason_codes == ("MISSING_REQUIRED_FIELD",)
    assert json.dumps(result.payload) == (
        '{"events": ["2026-08-21", "2026-08-21T12:00:00+00:00", "12:30:00", -0.0]}'
    )
    assert original == [date(2026, 8, 21), NOW, time(12, 30), -0.0]


def test_yaml_date_cannot_become_an_absence_signal_during_serialization() -> None:
    contract = resultseal.load_contract({
        "schema_version": "1",
        "claim_type": "not_found",
        "required_fields": [],
        "freshness": {"mode": "not_required"},
        "source_ref": CONTRACT.source_ref,
        "target_ref": CONTRACT.target_ref,
        "not_found_sentinel": "2026-01-01",
    })
    typed = resultseal.check(_yaml_customer("status: 2026-01-01"), contract, now=NOW)
    quoted = resultseal.check(_yaml_customer('status: "2026-01-01"'), contract, now=NOW)
    assert not typed.sealed
    assert quoted.sealed
    assert typed.payload == quoted.payload == {"status": "2026-01-01"}


@pytest.mark.parametrize("key", ["2026-01-01", "42"])
def test_yaml_keys_must_already_be_strings(key: str) -> None:
    with pytest.raises(SchemaInvalidError):
        resultseal.check(_yaml_customer(f"{key}: item"), CONTRACT, now=NOW)
    result = resultseal.check(_yaml_customer(f'"{key}": item'), CONTRACT, now=NOW)
    assert result.payload == {key: "item"}


def test_yaml_dates_remain_invalid_as_contract_references(tmp_path: Path) -> None:
    path = tmp_path / "contract.yaml"
    path.write_text(
        'schema_version: "1"\nclaim_type: found\nrequired_fields: []\n'
        'freshness: {mode: not_required}\nsource_ref: 2026-01-01\ntarget_ref: t\n',
        encoding="utf-8",
    )
    with pytest.raises(ContractInvalidError, match="source_ref"):
        resultseal.load_contract(path)


@pytest.mark.parametrize("value", ["2026-02-30", "2026-01-01T12:00:00+40:00", "!!timestamp nope"])
def test_invalid_yaml_timestamp_fails_before_evaluation(value: str) -> None:
    with pytest.raises(ParseFailedError):
        resultseal.check(_yaml_customer(f"seen: {value}"), CONTRACT, now=NOW)


def test_seal_raises_with_reason_codes_when_blocked() -> None:
    with pytest.raises(BlockedObservation, match="EMPTY_WITHOUT_NOT_FOUND_SENTINEL") as info:
        resultseal.seal(_customer([]), CONTRACT, now=NOW)
    assert info.value.reason_codes == ("EMPTY_WITHOUT_NOT_FOUND_SENTINEL",)
    assert info.value.result.truth_state is TruthState.EMPTY


def test_blocked_observation_is_not_an_input_error() -> None:
    assert not issubclass(BlockedObservation, ResultSealError)


def test_check_returns_blocked_results_instead_of_raising() -> None:
    result = resultseal.check(_customer({"customer_id": "42"}), CONTRACT, now=NOW)
    assert not result.sealed
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is TruthState.PARTIAL
    assert result.reason_codes == ("MISSING_REQUIRED_FIELD",)


def test_check_rejects_non_mapping_input() -> None:
    with pytest.raises(SchemaInvalidError):
        resultseal.check([], CONTRACT, now=NOW)  # type: ignore[arg-type]


def test_check_requires_timezone_aware_now() -> None:
    with pytest.raises(InvalidArgumentError):
        resultseal.check(_customer([]), CONTRACT, now=datetime(2026, 1, 1))


def test_check_enforces_input_limits() -> None:
    nested: object = {}
    for _ in range(40):
        nested = {"n": nested}
    with pytest.raises(LimitExceededError):
        resultseal.check(_customer(nested), CONTRACT, now=NOW)
    relaxed = Limits(max_depth=64)
    assert not resultseal.check(_customer(nested), CONTRACT, now=NOW, limits=relaxed).sealed


def test_load_contract_accepts_paths_and_mappings() -> None:
    path = EXAMPLES / "customer_contract.json"
    from_mapping = resultseal.load_contract(json.loads(path.read_text(encoding="utf-8")))
    assert resultseal.load_contract(str(path)) == from_mapping == CONTRACT


@pytest.mark.parametrize("example", ["mcp_result.json", "http_empty.json"])
def test_record_is_byte_identical_to_cli_json(
    example: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path = EXAMPLES / example
    main(["check", str(path), "--contract", str(EXAMPLES / "customer_contract.json"),
          "--now", "2026-08-21T12:00:00Z"])
    cli_output = capsys.readouterr().out.strip()
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert render_json(resultseal.check(raw, CONTRACT, now=NOW).record()) == cli_output


@pytest.mark.parametrize(
    "path",
    [p for p in sorted(FIXTURES.glob("*.yaml")) if p.name != "unsafe-input.yaml"],
    ids=lambda p: p.name,
)
def test_api_meets_every_fixture_expectation(path: Path) -> None:
    bundle = load_fixture_file(path, Limits())
    assert bundle.contract is not None
    result = resultseal.check(bundle.raw_input, bundle.contract, now=NOW)
    evaluation = Evaluation(result.decision, result.truth_state, result.reason_codes)
    assert expectation_matches(bundle.expected, evaluation)


def test_public_names_resolve() -> None:
    for name in resultseal.__all__:
        assert hasattr(resultseal, name), name


def test_check_result_event_for_sealed_and_blocked() -> None:
    sealed = resultseal.check(
        {**_customer({"customer_id": "42", "name": "Ada"}), "tool_name": "get_customer"},
        CONTRACT,
        now=NOW,
    )
    sealed_event = sealed.event(contract_name="customer_contract.json")
    assert sealed_event["event_type"] == "resultseal.decision"
    assert sealed_event["tool_name"] == "get_customer"
    assert sealed_event["contract"] == "customer_contract.json"
    assert sealed_event["decision"] == "sealed"
    assert sealed_event["error_code"] is None
    assert sealed_event["deterministic_fingerprint"] == sealed.record()["deterministic_fingerprint"]

    blocked = resultseal.check(
        {**_customer({"customer_id": "42"}), "tool_name": "get_customer"},
        CONTRACT,
        now=NOW,
    )
    blocked_event = blocked.event(contract_name="customer_contract.json")
    assert blocked_event["decision"] == "blocked"
    assert blocked_event["error_code"] == "MISSING_REQUIRED_FIELD"
    assert blocked_event["reason_codes"] == ["MISSING_REQUIRED_FIELD"]
    assert "Ada" not in json.dumps(blocked_event)


def test_blocked_observation_event_matches_result_event() -> None:
    with pytest.raises(BlockedObservation) as info:
        resultseal.seal(
            {**_customer([]), "tool_name": "get_customer"},
            CONTRACT,
            now=NOW,
        )
    exc = info.value
    event = exc.event(contract_name="customer_contract.json")
    assert event == exc.result.event(contract_name="customer_contract.json")
    assert event["event_type"] == "resultseal.decision"
    assert event["decision"] == "blocked"
    assert event["error_code"] == "EMPTY_WITHOUT_NOT_FOUND_SENTINEL"
