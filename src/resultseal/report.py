"""Decision records, CI reports, and structured observability events.

The decision record contains exactly the R8.1 fields; it never carries raw
payloads, headers, or wall-clock timestamps. JSON, JUnit XML, and SARIF 2.1.0
rendering are deterministic so replays are byte-identical. Markdown rendering
targets a developer terminal.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from resultseal.canonical import FINGERPRINT_KEY, canonical_json, decision_fingerprint
from resultseal.models import Contract, JsonValue, ObservationEnvelope
from resultseal.rules import Evaluation

_SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
_REPOSITORY_URL = "https://github.com/sx4im/resultseal"
_MAX_EVENT_MESSAGE_LEN = 240
_REDACTED = "[REDACTED]"
_INVALID_XML_CHAR = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


@dataclass(frozen=True)
class ReplayOutcome:
    """Result of replaying one fixture against its declared expectation."""

    fixture: str
    path: str
    matched: bool
    expected: str
    actual: str
    reason_codes: tuple[str, ...]
    fingerprint: str | None = None


def build_record(
    evaluation: Evaluation,
    envelope: ObservationEnvelope,
    contract: Contract,
    *,
    resultseal_version: str,
) -> dict[str, JsonValue]:
    """Assemble the normalized decision record (no fingerprint yet)."""
    return {
        "resultseal_version": resultseal_version,
        "decision": evaluation.decision.value,
        "truth_state": evaluation.truth_state.value,
        "claim_type": contract.claim_type.value,
        "reason_codes": list(evaluation.reason_codes),
        "observation_id": envelope.observation_id,
        "tool_call_id": envelope.tool_call_id,
        "source_ref": envelope.source_ref,
        "evidence_refs": list(envelope.evidence_refs),
    }


def with_fingerprint(record: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Return a copy of *record* with its deterministic fingerprint added."""
    stamped = dict(record)
    stamped[FINGERPRINT_KEY] = decision_fingerprint(record)
    return stamped


def redact_record(
    record: Mapping[str, JsonValue], fields: Sequence[str]
) -> dict[str, JsonValue]:
    """Replace named top-level fields with ``[REDACTED]`` (original untouched)."""
    redacted = dict(record)
    for name in fields:
        if name in redacted:
            redacted[name] = _REDACTED
    return redacted


def render_json(record: Mapping[str, JsonValue]) -> str:
    """Canonical JSON text: stable across processes and replays."""
    return canonical_json(dict(record)).decode("utf-8")


def render_markdown(
    record: Mapping[str, JsonValue],
    *,
    input_summary: str,
    normalized_state: str,
    clock_note: str | None = None,
) -> str:
    """Terminal-readable report with the six CLI_CONTRACT sections."""
    codes_raw = record.get("reason_codes")
    if isinstance(codes_raw, list) and codes_raw:
        codes_text = ", ".join(str(code) for code in codes_raw)
    else:
        codes_text = _REDACTED if codes_raw == _REDACTED else "(none)"
    evidence_raw = record.get("evidence_refs")
    if isinstance(evidence_raw, list) and evidence_raw:
        evidence_text = "\n".join(f"- {ref}" for ref in evidence_raw)
    else:
        evidence_text = _REDACTED if evidence_raw == _REDACTED else "(none)"
    lines = [
        "# ResultSeal Report",
        "",
        "## Input",
        input_summary,
        "",
        "## Normalized state",
        normalized_state,
        "",
        "## Claim",
        f"claim_type: {record.get('claim_type')}",
        "",
        "## Decision",
        f"{record.get('decision')} (truth_state: {record.get('truth_state')})",
        "",
        "## Reason codes",
        codes_text,
        "",
        "## Evidence",
        evidence_text,
        "",
        f"fingerprint: {record.get(FINGERPRINT_KEY)}",
    ]
    if clock_note:
        lines.insert(len(lines) - 1, f"reference clock: {clock_note}")
    return "\n".join(lines) + "\n"


def render_junit(outcomes: Sequence[ReplayOutcome]) -> str:
    """Deterministic JUnit XML for ``resultseal replay --format junit``."""
    tests = str(len(outcomes))
    failures = str(sum(1 for outcome in outcomes if not outcome.matched))
    root = ET.Element(
        "testsuites",
        {"name": "resultseal", "tests": tests, "failures": failures, "errors": "0"},
    )
    suite = ET.SubElement(
        root,
        "testsuite",
        {"name": "resultseal.replay", "tests": tests, "failures": failures, "errors": "0"},
    )
    for outcome in outcomes:
        case = ET.SubElement(
            suite,
            "testcase",
            {"classname": "resultseal.replay", "name": outcome.fixture},
        )
        if not outcome.matched:
            failure = ET.SubElement(
                case,
                "failure",
                {
                    "type": "MISMATCH",
                    "message": f"expected {outcome.expected}; actual {outcome.actual}",
                },
            )
            codes_text = ", ".join(outcome.reason_codes) if outcome.reason_codes else "(none)"
            detail_lines = [
                f"expected: {outcome.expected}",
                f"actual: {outcome.actual}",
                f"reason_codes: {codes_text}",
            ]
            if outcome.fingerprint is not None:
                detail_lines.append(f"fingerprint: {outcome.fingerprint}")
            failure.text = "\n".join(detail_lines)
    ET.indent(root, space="  ")
    # ElementTree escapes markup but permits code points forbidden in XML 1.0.
    xml = ET.tostring(root, encoding="unicode", xml_declaration=True)
    return _INVALID_XML_CHAR.sub("\ufffd", xml)


def render_sarif(
    outcomes: Sequence[ReplayOutcome], *, resultseal_version: str
) -> str:
    """Deterministic SARIF 2.1.0 canonical JSON for ``resultseal replay --format sarif``."""
    results: list[JsonValue] = []
    rule_ids: set[str] = set()
    for outcome in outcomes:
        if outcome.matched:
            continue
        rule_id = outcome.reason_codes[0] if outcome.reason_codes else "REPLAY_MISMATCH"
        rule_ids.add(rule_id)
        uri = Path(outcome.path).as_posix().replace("\\", "/")
        reason_codes_json: list[JsonValue] = list(outcome.reason_codes)
        results.append(
            {
                "ruleId": rule_id,
                "level": "error",
                "message": {
                    "text": (
                        f"Fixture {outcome.fixture} mismatch: "
                        f"expected {outcome.expected}; actual {outcome.actual}"
                    )
                },
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": uri},
                        }
                    }
                ],
                "properties": {
                    "fixture": outcome.fixture,
                    "expected": outcome.expected,
                    "actual": outcome.actual,
                    "reason_codes": reason_codes_json,
                    "deterministic_fingerprint": outcome.fingerprint,
                },
            }
        )
    rules: list[JsonValue] = [
        {
            "id": rule_id,
            "name": rule_id,
            "shortDescription": {"text": f"ResultSeal replay check: {rule_id}"},
        }
        for rule_id in sorted(rule_ids)
    ]
    document: dict[str, JsonValue] = {
        "$schema": _SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "ResultSeal",
                        "version": resultseal_version,
                        "informationUri": _REPOSITORY_URL,
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }
    return render_json(document)


def build_decision_event(
    record: Mapping[str, JsonValue],
    *,
    tool_name: str,
    contract: str | None = None,
) -> dict[str, JsonValue]:
    """Build a structured JSON decision event without raw payloads or timestamps."""
    codes_raw = record.get("reason_codes")
    codes = [str(code) for code in codes_raw] if isinstance(codes_raw, list) else []
    decision = record.get("decision")
    error_code: str | None = codes[0] if decision != "sealed" and codes else None
    fp_raw = record.get(FINGERPRINT_KEY)
    fingerprint = fp_raw if isinstance(fp_raw, str) else decision_fingerprint(record)
    reason_codes_json: list[JsonValue] = list(codes)
    return {
        "event_type": "resultseal.decision",
        "tool_name": tool_name,
        "contract": contract,
        "decision": decision,
        "truth_state": record.get("truth_state"),
        "claim_type": record.get("claim_type"),
        "reason_codes": reason_codes_json,
        "error_code": error_code,
        "deterministic_fingerprint": fingerprint,
        "observation_id": record.get("observation_id"),
        "tool_call_id": record.get("tool_call_id"),
        "source_ref": record.get("source_ref"),
        "resultseal_version": record.get("resultseal_version"),
    }


def build_error_event(
    *,
    tool_name: str,
    error_code: str,
    message: str,
    contract: str | None = None,
    resultseal_version: str,
) -> dict[str, JsonValue]:
    """Build a fingerprinted structured JSON error event for blocked failures."""
    event: dict[str, JsonValue] = {
        "event_type": "resultseal.error",
        "decision": "blocked",
        "tool_name": tool_name,
        "contract": contract,
        "error_code": error_code,
        "reason_codes": [error_code],
        "message": message[:_MAX_EVENT_MESSAGE_LEN],
        "resultseal_version": resultseal_version,
    }
    return with_fingerprint(event)
