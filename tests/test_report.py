"""Report tests: exact record shape, fingerprints, rendering, redaction."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET

from resultseal import __version__
from resultseal.canonical import decision_fingerprint
from resultseal.models import (
    ClaimType,
    Contract,
    Decision,
    FreshnessMode,
    ObservationEnvelope,
    TransportState,
    TruthState,
)
from resultseal.report import (
    ReplayOutcome,
    build_decision_event,
    build_error_event,
    build_record,
    redact_record,
    render_json,
    render_junit,
    render_markdown,
    render_sarif,
    with_fingerprint,
)
from resultseal.rules import Evaluation

VERSION = __version__

ENVELOPE = ObservationEnvelope(
    observation_id="obs-demo",
    tool_call_id="call-demo",
    tool_name="lookup_customer",
    target_ref="customer:42",
    transport_state=TransportState.TRANSPORTED,
    truth_state=TruthState.OBSERVED,
    source_ref="fixture://directory",
    observed_at="2026-08-21T10:00:00Z",
    content_hash="sha256:" + "1" * 64,
)

CONTRACT = Contract(
    claim_type=ClaimType.READ_COMPLETE,
    required_fields=("customer_id", "name", "email"),
    freshness_mode=FreshnessMode.SOURCE_VERSION,
    max_age_seconds=None,
    min_source_version="revision-17",
    source_ref="fixture://directory",
    target_ref="customer:42",
)

EVALUATION = Evaluation(
    decision=Decision.BLOCKED,
    truth_state=TruthState.PARTIAL,
    reason_codes=("MISSING_REQUIRED_FIELD",),
)


def test_record_has_exactly_the_specified_fields() -> None:
    record = build_record(EVALUATION, ENVELOPE, CONTRACT, resultseal_version=VERSION)
    assert set(record) == {
        "resultseal_version",
        "decision",
        "truth_state",
        "claim_type",
        "reason_codes",
        "observation_id",
        "tool_call_id",
        "source_ref",
        "evidence_refs",
    }


def test_fingerprint_added_last_and_stable() -> None:
    record = build_record(EVALUATION, ENVELOPE, CONTRACT, resultseal_version=VERSION)
    stamped = with_fingerprint(record)
    fingerprint = stamped["deterministic_fingerprint"]
    assert isinstance(fingerprint, str)
    assert fingerprint.startswith("sha256:")
    assert with_fingerprint(record) == stamped


def test_render_json_is_byte_stable_and_parses() -> None:
    record = with_fingerprint(
        build_record(EVALUATION, ENVELOPE, CONTRACT, resultseal_version=VERSION)
    )
    first = render_json(record)
    second = render_json(record)
    assert first == second
    assert json.loads(first)["decision"] == "blocked"


def test_render_markdown_sections() -> None:
    record = with_fingerprint(
        build_record(EVALUATION, ENVELOPE, CONTRACT, resultseal_version=VERSION)
    )
    text = render_markdown(
        record,
        input_summary="HTTP 200 from fixture://directory targeting customer:42",
        normalized_state=(
            f"transport={ENVELOPE.transport_state.value} "
            f"observed={ENVELOPE.truth_state.value}"
        ),
        clock_note="2026-08-21T12:00:00Z",
    )
    for heading in ("Input", "Normalized state", "Claim", "Decision", "Reason codes", "Evidence"):
        assert f"## {heading}" in text
    assert "MISSING_REQUIRED_FIELD" in text


def test_redaction_replaces_named_fields() -> None:
    record = build_record(EVALUATION, ENVELOPE, CONTRACT, resultseal_version=VERSION)
    redacted = redact_record(record, ("source_ref",))
    assert redacted["source_ref"] == "[REDACTED]"
    assert record["source_ref"] == "fixture://directory"  # original untouched


def test_no_payload_in_record() -> None:
    record = build_record(EVALUATION, ENVELOPE, CONTRACT, resultseal_version=VERSION)
    encoded = json.dumps(record)
    assert "Ada" not in encoded
    assert "customer_id" not in encoded


def test_render_junit_pass_and_mismatch_and_determinism() -> None:
    outcomes = [
        ReplayOutcome(
            fixture="complete-fresh",
            path="fixtures/complete-fresh.yaml",
            matched=True,
            expected="complete/sealed",
            actual="complete/sealed",
            reason_codes=(),
            fingerprint="sha256:" + "a" * 64,
        ),
        ReplayOutcome(
            fixture="empty-result",
            path="fixtures/empty-result.yaml",
            matched=False,
            expected="*/sealed",
            actual="empty/blocked (EMPTY_WITHOUT_NOT_FOUND_SENTINEL)",
            reason_codes=("EMPTY_WITHOUT_NOT_FOUND_SENTINEL",),
            fingerprint="sha256:" + "b" * 64,
        ),
        ReplayOutcome(
            fixture="unsafe-input",
            path="fixtures/unsafe-input.yaml",
            matched=False,
            expected="rejected (PARSE_FAILED)",
            actual="rejected (UNSAFE_INPUT)",
            reason_codes=("UNSAFE_INPUT",),
            fingerprint=None,
        ),
    ]
    xml_first = render_junit(outcomes)
    xml_second = render_junit(outcomes)
    assert xml_first == xml_second

    root = ET.fromstring(xml_first)
    assert root.tag == "testsuites"
    assert root.attrib == {"name": "resultseal", "tests": "3", "failures": "2", "errors": "0"}
    suites = list(root)
    assert len(suites) == 1
    suite = suites[0]
    assert suite.tag == "testsuite"
    assert suite.attrib == {
        "name": "resultseal.replay",
        "tests": "3",
        "failures": "2",
        "errors": "0",
    }

    cases = list(suite)
    assert [c.attrib["name"] for c in cases] == [
        "complete-fresh",
        "empty-result",
        "unsafe-input",
    ]
    assert all(c.attrib["classname"] == "resultseal.replay" for c in cases)
    assert list(cases[0]) == []

    failure = cases[1].find("failure")
    assert failure is not None
    assert failure.attrib["type"] == "MISMATCH"
    assert "expected */sealed" in failure.attrib["message"]
    assert "actual empty/blocked" in failure.attrib["message"]
    body = failure.text or ""
    assert "EMPTY_WITHOUT_NOT_FOUND_SENTINEL" in body
    assert f"fingerprint: sha256:{'b' * 64}" in body

    rej_failure = cases[2].find("failure")
    assert rej_failure is not None
    assert "fingerprint:" not in (rej_failure.text or "")


def test_render_sarif_all_matched_emits_zero_results() -> None:
    outcomes = [
        ReplayOutcome(
            fixture="complete-fresh",
            path="fixtures/complete-fresh.yaml",
            matched=True,
            expected="complete/sealed",
            actual="complete/sealed",
            reason_codes=(),
            fingerprint="sha256:" + "a" * 64,
        ),
    ]
    rendered = render_sarif(outcomes, resultseal_version=VERSION)
    assert rendered == render_sarif(outcomes, resultseal_version=VERSION)
    doc = json.loads(rendered)
    assert doc["$schema"] == "https://json.schemastore.org/sarif-2.1.0.json"
    assert doc["version"] == "2.1.0"
    [run] = doc["runs"]
    assert run["tool"]["driver"] == {
        "name": "ResultSeal",
        "version": VERSION,
        "informationUri": "https://github.com/sx4im/resultseal",
        "rules": [],
    }
    assert run["results"] == []


def test_junit_replaces_xml_invalid_characters_in_attributes_and_text() -> None:
    outcome = ReplayOutcome(
        fixture="name\x00\x01",
        path="test.yaml",
        matched=False,
        expected="sealed\uffff",
        actual="blocked",
        reason_codes=("MISSING_REQUIRED_FIELD",),
    )
    root = ET.fromstring(render_junit([outcome]))
    case = root.find("./testsuite/testcase")
    assert case is not None and case.attrib["name"] == "name\ufffd\ufffd"
    assert "sealed\ufffd" in (case.findtext("failure") or "")


def test_render_sarif_mismatches_and_fallback_rule_id() -> None:
    outcomes = [
        ReplayOutcome(
            fixture="empty-result",
            path=r"fixtures\empty-result.yaml",
            matched=False,
            expected="*/sealed",
            actual="empty/blocked",
            reason_codes=("EMPTY_WITHOUT_NOT_FOUND_SENTINEL",),
            fingerprint="sha256:" + "c" * 64,
        ),
        ReplayOutcome(
            fixture="no-code-mismatch",
            path="fixtures/no-code.yaml",
            matched=False,
            expected="empty/blocked",
            actual="complete/sealed",
            reason_codes=(),
            fingerprint="sha256:" + "d" * 64,
        ),
    ]
    first = render_sarif(outcomes, resultseal_version=VERSION)
    second = render_sarif(outcomes, resultseal_version=VERSION)
    assert first == second
    [run] = json.loads(first)["runs"]
    assert [rule["id"] for rule in run["tool"]["driver"]["rules"]] == [
        "EMPTY_WITHOUT_NOT_FOUND_SENTINEL",
        "REPLAY_MISMATCH",
    ]
    res0, res1 = run["results"]
    assert res0["ruleId"] == "EMPTY_WITHOUT_NOT_FOUND_SENTINEL"
    assert res0["level"] == "error"
    assert (
        res0["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
        == "fixtures/empty-result.yaml"
    )
    assert res0["properties"] == {
        "fixture": "empty-result",
        "expected": "*/sealed",
        "actual": "empty/blocked",
        "reason_codes": ["EMPTY_WITHOUT_NOT_FOUND_SENTINEL"],
        "deterministic_fingerprint": "sha256:" + "c" * 64,
    }
    assert res1["ruleId"] == "REPLAY_MISMATCH"


def test_build_decision_event_blocked_and_sealed() -> None:
    blocked_record = with_fingerprint(
        build_record(EVALUATION, ENVELOPE, CONTRACT, resultseal_version=VERSION)
    )
    blocked_event = build_decision_event(
        blocked_record, tool_name=ENVELOPE.tool_name, contract="lookup_customer.json"
    )
    assert set(blocked_event) == {
        "event_type",
        "tool_name",
        "contract",
        "decision",
        "truth_state",
        "claim_type",
        "reason_codes",
        "error_code",
        "deterministic_fingerprint",
        "observation_id",
        "tool_call_id",
        "source_ref",
        "resultseal_version",
    }
    assert blocked_event["event_type"] == "resultseal.decision"
    assert blocked_event["tool_name"] == "lookup_customer"
    assert blocked_event["contract"] == "lookup_customer.json"
    assert blocked_event["decision"] == "blocked"
    assert blocked_event["error_code"] == "MISSING_REQUIRED_FIELD"
    assert blocked_event["deterministic_fingerprint"] == blocked_record["deterministic_fingerprint"]

    # Also works if caller passes an unfingerprinted record.
    unfingerprinted = build_record(EVALUATION, ENVELOPE, CONTRACT, resultseal_version=VERSION)
    assert build_decision_event(
        unfingerprinted, tool_name=ENVELOPE.tool_name, contract="lookup_customer.json"
    ) == blocked_event

    sealed_eval = Evaluation(Decision.SEALED, TruthState.SEALED, ())
    sealed_record = with_fingerprint(
        build_record(sealed_eval, ENVELOPE, CONTRACT, resultseal_version=VERSION)
    )
    sealed_event = build_decision_event(sealed_record, tool_name=ENVELOPE.tool_name)
    assert sealed_event["decision"] == "sealed"
    assert sealed_event["error_code"] is None
    assert sealed_event["contract"] is None


def test_build_error_event_truncates_and_fingerprints() -> None:
    long_msg = "x" * 300
    event = build_error_event(
        tool_name="mcp__crm__get_customer",
        error_code="CONTRACT_INVALID",
        message=long_msg,
        contract="mcp__crm__get_customer.json",
        resultseal_version=VERSION,
    )
    assert event["event_type"] == "resultseal.error"
    assert event["decision"] == "blocked"
    assert event["tool_name"] == "mcp__crm__get_customer"
    assert event["contract"] == "mcp__crm__get_customer.json"
    assert event["error_code"] == "CONTRACT_INVALID"
    assert event["reason_codes"] == ["CONTRACT_INVALID"]
    assert event["message"] == "x" * 240
    assert event["resultseal_version"] == VERSION
    fp = event["deterministic_fingerprint"]
    assert isinstance(fp, str) and fp.startswith("sha256:")
    assert decision_fingerprint(event) == fp
