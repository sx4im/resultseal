"""Schema conformance tests: shipped examples and fixture contracts validate."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import jsonschema
import pytest
import yaml

from resultseal.errors import ContractInvalidError, SchemaInvalidError
from resultseal.models import Contract, ObservationEnvelope
from resultseal.normalize import normalize
from resultseal.rules import ReferenceClock
from resultseal.scaffold import infer_contract, list_templates, render_template

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = REPO_ROOT / "schemas"
EXAMPLES = REPO_ROOT / "examples"
FIXTURES = REPO_ROOT / "fixtures"

CLOCK = ReferenceClock(now=datetime(2026, 8, 21, 10, 0, 1, tzinfo=UTC))

ENVELOPE_REQUIRED = frozenset(
    {
        "schema_version",
        "observation_id",
        "tool_call_id",
        "tool_name",
        "target_ref",
        "transport_state",
        "truth_state",
        "source_ref",
        "observed_at",
        "content_hash",
        "evidence_refs",
        "reason_codes",
    }
)


def _load_schema(name: str) -> dict[str, object]:
    schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    assert isinstance(schema, dict)
    return schema


def test_envelope_schema_required_fields_unchanged() -> None:
    schema = _load_schema("observation-envelope.v1.json")
    assert isinstance(schema["required"], list)
    assert set(schema["required"]) == ENVELOPE_REQUIRED
    assert schema["additionalProperties"] is False
    assert isinstance(schema["properties"], dict)
    assert schema["properties"]["schema_version"] == {"const": "1"}


def test_contract_schema_has_min_source_version() -> None:
    schema = _load_schema("contract.v1.json")
    assert isinstance(schema["properties"], dict)
    assert schema["properties"]["min_source_version"] == {
        "type": ["string", "null"],
        "minLength": 1,
        "maxLength": 256,
    }


@pytest.mark.parametrize(
    "change",
    [
        {"freshness": {"mode": "source_version"}},
        {"freshness": {"mode": "source_version"}, "min_source_version": None},
        {"freshness": {"mode": "max_age_seconds"}},
        {"freshness": {"mode": "max_age_seconds", "max_age_seconds": None}},
        {"freshness": {"mode": "not_required", "max_age_seconds": 1}},
        {"min_source_version": ""},
        {"not_found_sentinel": ""},
        {"non_empty_fields": None},
        {"non_empty_fields": "data"},
        {"non_empty_fields": [""]},
        {"non_empty_fields": [1]},
        {"non_empty_fields": ["x" * 257]},
        {"non_empty_fields": ["data"] * 65},
        {"required_values": None},
        {"required_values": []},
        {"required_values": {"": True}},
        {"required_values": {"x" * 257: True}},
        {"required_values": {"ok": 1}},
        {"required_values": {"ok": None}},
        {"required_values": {"ok": []}},
        {"required_values": {"ok": {}}},
        {"required_values": {"status": "  \n"}},
        {"required_values": {"status": "x" * 257}},
        {"required_values": {str(i): True for i in range(65)}},
        {"claim_type": "effect_observed", "effect_evidence_required": False},
        {"claim_type": "task_complete", "effect_evidence_required": False},
        {"claim_type": "task_complete", "effect_evidence_required": None},
        {"claim_type": "effect_observed", "effect_evidence_required": 1},
    ],
)
def test_contract_schema_rejects_invalid_settings_like_the_model(change: dict[str, object]) -> None:
    raw = {
        "schema_version": "1",
        "claim_type": "found",
        "required_fields": [],
        "freshness": {"mode": "not_required"},
        "source_ref": "s",
        "target_ref": "t",
        **change,
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(raw, _load_schema("contract.v1.json"))
    with pytest.raises(ContractInvalidError):
        Contract.from_dict(raw)


def test_optional_field_limits_are_independent() -> None:
    names = ["x" * 256, *(str(i) for i in range(63))]
    raw = json.loads((EXAMPLES / "customer_contract.json").read_text(encoding="utf-8"))
    raw["non_empty_fields"] = names
    raw["required_values"] = {key: "a" * 256 for key in names}
    raw["required_values"]["0"] = False
    jsonschema.validate(raw, _load_schema("contract.v1.json"))
    contract = Contract.from_dict(raw)
    assert contract.non_empty_fields == tuple(names)
    assert contract.required_values == raw["required_values"]


@pytest.mark.parametrize("claim_type", ["effect_observed", "task_complete"])
def test_contract_schema_accepts_omitted_and_resolved_evidence_flag(claim_type: str) -> None:
    raw = {
        "schema_version": "1",
        "claim_type": claim_type,
        "required_fields": ["status"],
        "freshness": {"mode": "not_required"},
        "source_ref": "s",
        "target_ref": "t",
    }
    schema = _load_schema("contract.v1.json")
    jsonschema.validate(raw, schema)
    resolved = Contract.from_dict(raw).to_dict()
    assert resolved["effect_evidence_required"] is True
    jsonschema.validate(resolved, schema)


def test_envelope_round_trip_without_optional_fields() -> None:
    envelope = normalize({"body": {}, "source_ref": "s", "target_ref": "t"}, CLOCK).envelope
    raw = {key: value for key, value in envelope.to_dict().items() if key in ENVELOPE_REQUIRED}
    jsonschema.validate(raw, _load_schema("observation-envelope.v1.json"))
    restored = ObservationEnvelope.from_dict(raw)
    assert restored.metadata == {}
    assert restored.source_version is None


@pytest.mark.parametrize(
    "change",
    [
        {"metadata": None},
        {"evidence_refs": None},
        {"reason_codes": None},
        {"reason_codes": ["X" * 65]},
        {"evidence_refs": [" \n"]},
        {"source_version": ""},
        {"observed_at": "x" * 65},
    ],
)
def test_envelope_schema_rejects_invalid_fields_like_the_model(change: dict[str, object]) -> None:
    envelope = normalize({"body": {}, "source_ref": "s", "target_ref": "t"}, CLOCK).envelope
    raw = {**envelope.to_dict(), **change}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(raw, _load_schema("observation-envelope.v1.json"))
    with pytest.raises(SchemaInvalidError):
        ObservationEnvelope.from_dict(raw)


@pytest.mark.parametrize(
    "example", sorted(EXAMPLES.glob("*.json")), ids=lambda p: p.name
)
def test_shipped_examples_validate(example: Path) -> None:
    raw = json.loads(example.read_text(encoding="utf-8"))
    if "claim_type" in raw:
        jsonschema.validate(raw, _load_schema("contract.v1.json"))
        return
    # Raw-response example: not itself a schema document, but it must
    # normalize into an envelope that satisfies the v1 envelope schema.
    normalization = normalize(raw, CLOCK)
    jsonschema.validate(
        normalization.envelope.to_dict(), _load_schema("observation-envelope.v1.json")
    )


@pytest.mark.parametrize(
    "fixture", sorted(FIXTURES.glob("*.yaml")), ids=lambda p: p.name
)
def test_embedded_fixture_contracts_validate(fixture: Path) -> None:
    doc = yaml.safe_load(fixture.read_text(encoding="utf-8"))
    if isinstance(doc, dict) and isinstance(doc.get("contract"), dict):
        jsonschema.validate(doc["contract"], _load_schema("contract.v1.json"))


@pytest.mark.parametrize("template_name", list_templates())
def test_scaffold_templates_validate_against_contract_schema(template_name: str) -> None:
    doc = json.loads(render_template(template_name))
    jsonschema.validate(doc, _load_schema("contract.v1.json"))


@pytest.mark.parametrize(
    ("samples", "kwargs"),
    [
        ([{"id": 1, "name": "Ada"}], {"tool_name": "mcp__crm__get_customer"}),
        ([[{"id": 1}]], {"tool_name": "mcp__crm__list"}),
        (
            [{"content": [{"type": "text", "text": '{"number": 1}'}], "isError": False}],
            {"tool_name": "mcp__github__get_issue"},
        ),
        (
            [{"status_code": 200, "body": {"ok": True}}],
            {"tool_name": "mcp__deploy__run", "claim_type": "effect_observed"},
        ),
        (
            [{"status": "NOT_FOUND"}],
            {
                "tool_name": "mcp__crm__find",
                "claim_type": "not_found",
                "not_found_sentinel": "NOT_FOUND",
            },
        ),
    ],
)
def test_inferred_contracts_validate_against_contract_schema(
    samples: list[object], kwargs: dict[str, str]
) -> None:
    doc = json.loads(infer_contract(samples, **kwargs))
    jsonschema.validate(doc, _load_schema("contract.v1.json"))
