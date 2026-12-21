"""Phase 2 model tests: enum exhaustiveness, strictness, serialization, bounds."""

from __future__ import annotations

import copy
import json
import pickle
from collections.abc import Callable
from dataclasses import FrozenInstanceError, asdict
from types import MappingProxyType

import pytest

from resultseal.errors import ContractInvalidError, SchemaInvalidError
from resultseal.models import (
    ClaimType,
    Contract,
    Decision,
    FreshnessMode,
    ObservationEnvelope,
    TransportState,
    TruthState,
)

HASH = "sha256:" + "0" * 64


def envelope_kwargs(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "observation_id": "obs-1",
        "tool_call_id": "call-1",
        "tool_name": "lookup_customer",
        "target_ref": "customer:42",
        "transport_state": TransportState.TRANSPORTED,
        "truth_state": TruthState.OBSERVED,
        "source_ref": "fixture://directory",
        "observed_at": "2026-08-21T10:00:00Z",
        "content_hash": HASH,
    }
    base.update(overrides)
    return base


def envelope(**overrides: object) -> ObservationEnvelope:
    return ObservationEnvelope(**envelope_kwargs(**overrides))  # type: ignore[arg-type]


def contract_kwargs(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "claim_type": ClaimType.READ_COMPLETE,
        "required_fields": ("customer_id", "name", "email"),
        "freshness_mode": FreshnessMode.SOURCE_VERSION,
        "max_age_seconds": None,
        "min_source_version": "revision-17",
        "source_ref": "fixture://directory",
        "target_ref": "customer:42",
        "not_found_sentinel": None,
    }
    base.update(overrides)
    return base


def contract(**overrides: object) -> Contract:
    return Contract(**contract_kwargs(**overrides))  # type: ignore[arg-type]


def test_transport_states_exhaustive() -> None:
    assert {s.value for s in TransportState} == {
        "attempted",
        "dispatched",
        "transported",
        "transport_error",
    }


def test_truth_states_exhaustive() -> None:
    assert {s.value for s in TruthState} == {
        "observed",
        "complete",
        "empty",
        "not_found",
        "partial",
        "stale",
        "source_mismatch",
        "unverified_effect",
        "parse_error",
        "unknown",
        "sealed",
    }


def test_claim_types_exhaustive() -> None:
    assert {c.value for c in ClaimType} == {
        "found",
        "not_found",
        "read_complete",
        "effect_observed",
        "task_complete",
    }


def test_decision_values() -> None:
    assert {d.value for d in Decision} == {"sealed", "blocked"}


def test_unknown_enum_rejected() -> None:
    with pytest.raises(ValueError):
        TransportState("teleported")


def test_envelope_frozen() -> None:
    env = envelope()
    with pytest.raises(FrozenInstanceError):
        env.tool_name = "other"  # type: ignore[misc]


def test_envelope_metadata_is_immutable_mapping_proxy() -> None:
    raw_meta = {"key": "value"}
    e = envelope(metadata=raw_meta)
    assert isinstance(e.metadata, MappingProxyType)
    with pytest.raises(TypeError):
        e.metadata["key"] = "new_value"  # type: ignore[index]


def test_metadata_is_a_snapshot_even_when_given_a_proxy() -> None:
    original = {"protocol_conflict": True}
    env = envelope(metadata=MappingProxyType(original))
    original.clear()
    assert env.metadata["protocol_conflict"] is True


@pytest.mark.parametrize("value", [float("nan"), float("inf"), (), set(), b"data"])
def test_metadata_rejects_non_json_values(value: object) -> None:
    with pytest.raises(SchemaInvalidError):
        envelope(metadata={"value": value})


def test_envelope_roundtrip_json() -> None:
    env = envelope(evidence_refs=("e1",), reason_codes=("SEALED_WITH_REQUIRED_EVIDENCE",))
    encoded = json.dumps(env.to_dict())
    restored = ObservationEnvelope.from_dict(json.loads(encoded))
    assert restored == env


def test_envelope_rejects_missing_field() -> None:
    raw = envelope_kwargs()
    del raw["content_hash"]
    with pytest.raises(SchemaInvalidError) as excinfo:
        ObservationEnvelope.from_dict(raw)
    assert "content_hash" in str(excinfo.value)


def test_envelope_rejects_unknown_field() -> None:
    raw = envelope_kwargs(surprise="x")
    with pytest.raises(SchemaInvalidError):
        ObservationEnvelope.from_dict(raw)


def test_envelope_rejects_unknown_enum_string() -> None:
    raw = envelope().to_dict()
    raw["transport_state"] = "teleported"
    with pytest.raises(SchemaInvalidError, match="transport_state"):
        ObservationEnvelope.from_dict(raw)


def test_envelope_rejects_bad_content_hash() -> None:
    with pytest.raises(SchemaInvalidError):
        envelope(content_hash="md5:abc")


def test_envelope_rejects_bad_reason_code() -> None:
    with pytest.raises(SchemaInvalidError):
        envelope(reason_codes=("not_upper",))


def test_envelope_rejects_oversized_field() -> None:
    with pytest.raises(SchemaInvalidError):
        envelope(tool_name="t" * 257)


def test_envelope_rejects_nonscalar_metadata() -> None:
    with pytest.raises(SchemaInvalidError):
        envelope(metadata={"nested": {"a": 1}})


def test_envelope_rejects_oversized_evidence_list() -> None:
    with pytest.raises(SchemaInvalidError):
        envelope(evidence_refs=tuple(f"e{i}" for i in range(65)))


def test_contract_roundtrip_json() -> None:
    c = contract(not_found_sentinel="NOT_FOUND")
    restored = Contract.from_dict(json.loads(json.dumps(c.to_dict())))
    assert restored == c


def test_optional_field_checks_do_not_change_existing_contract_documents() -> None:
    raw = contract().to_dict()
    assert "non_empty_fields" not in raw
    assert "required_values" not in raw
    explicit = Contract.from_dict({**raw, "non_empty_fields": [], "required_values": {}})
    assert explicit == contract()
    assert explicit.to_dict() == raw


def test_required_values_are_a_hashable_contract_snapshot() -> None:
    original = {"ok": True, "status": "done"}
    c = contract(non_empty_fields=("items",), required_values=MappingProxyType(original))
    original.clear()
    with pytest.raises(TypeError):
        c.required_values["ok"] = False  # type: ignore[index]
    assert c.required_values == {"ok": True, "status": "done"}
    restored = Contract.from_dict(json.loads(json.dumps(c.to_dict())))
    assert {c: 1}[restored] == 1
    assert c != contract(non_empty_fields=("items",), required_values={"ok": False})


@pytest.fixture(params=[{}, {"required_values": {"ok": True, "status": "done"}}])
def copyable_contract(request: pytest.FixtureRequest) -> Contract:
    return contract(**request.param)


def test_asdict_returns_detached_json_values(copyable_contract: Contract) -> None:
    data = asdict(copyable_contract)
    assert json.loads(json.dumps(data))["required_values"] == copyable_contract.required_values
    data["required_values"]["extra"] = True
    assert "extra" not in copyable_contract.required_values


def pickle_round_trip(c: Contract) -> Contract:
    restored = pickle.loads(pickle.dumps(c))
    assert isinstance(restored, Contract)
    return restored


@pytest.mark.parametrize("clone", [copy.copy, copy.deepcopy, pickle_round_trip])
def test_contract_copies_preserve_immutable_values(
    copyable_contract: Contract, clone: Callable[[Contract], Contract]
) -> None:
    copied = clone(copyable_contract)
    assert copied == copyable_contract
    assert copied.to_dict() == copyable_contract.to_dict()
    assert repr(copied) == repr(copyable_contract)
    assert {copyable_contract: 1}[copied] == 1
    with pytest.raises(TypeError):
        copied.required_values["ok"] = False  # type: ignore[index]


@pytest.mark.parametrize(
    "invalid",
    [
        {"non_empty_fields": ["data"]},
        {"non_empty_fields": (None,)},
        {"non_empty_fields": ("",)},
        {"non_empty_fields": ("x" * 257,)},
        {"non_empty_fields": ("data",) * 65},
        {"required_values": None},
        {"required_values": [("ok", True)]},
        {"required_values": {1: True}},
        {"required_values": {"": False}},
        {"required_values": {"x" * 257: False}},
        {"required_values": {"ok": 1}},
        {"required_values": {"ok": " "}},
        {"required_values": {"ok": "x" * 257}},
        {"required_values": {str(i): True for i in range(65)}},
    ],
)
def test_direct_contract_validates_field_checks(invalid: dict[str, object]) -> None:
    with pytest.raises(ContractInvalidError):
        contract(**invalid)


@pytest.mark.parametrize(
    "claim_type, required",
    [
        (ClaimType.FOUND, False),
        (ClaimType.NOT_FOUND, False),
        (ClaimType.READ_COMPLETE, False),
        (ClaimType.EFFECT_OBSERVED, True),
        (ClaimType.TASK_COMPLETE, True),
    ],
)
def test_evidence_default_matches_claim_type(claim_type: ClaimType, required: bool) -> None:
    direct = contract(claim_type=claim_type)
    assert direct.effect_evidence_required is required
    raw = direct.to_dict()
    assert raw["effect_evidence_required"] is required
    assert Contract.from_dict(raw) == direct
    del raw["effect_evidence_required"]
    assert Contract.from_dict(raw) == direct


@pytest.mark.parametrize("claim_type", [ClaimType.EFFECT_OBSERVED, ClaimType.TASK_COMPLETE])
@pytest.mark.parametrize("flag", [False, None, 0, 1, "true"])
def test_effect_claims_reject_unsafe_evidence_flags(claim_type: ClaimType, flag: object) -> None:
    with pytest.raises(ContractInvalidError, match="effect_evidence_required") as exc:
        contract(claim_type=claim_type, effect_evidence_required=flag)
    assert exc.value.code == "CONTRACT_INVALID"


def test_contract_rejects_unknown_key() -> None:
    raw = contract().to_dict()
    raw["policy"] = "extra"
    with pytest.raises(ContractInvalidError):
        Contract.from_dict(raw)


def test_contract_rejects_missing_key() -> None:
    raw = contract().to_dict()
    del raw["required_fields"]
    with pytest.raises(ContractInvalidError):
        Contract.from_dict(raw)


def test_contract_rejects_bad_claim() -> None:
    with pytest.raises(ContractInvalidError):
        contract(claim_type="omniscient")


def test_contract_rejects_oversized_required_fields() -> None:
    with pytest.raises(ContractInvalidError):
        contract(required_fields=tuple(f"f{i}" for i in range(65)))


def test_contract_rejects_max_age_out_of_range() -> None:
    with pytest.raises(ContractInvalidError):
        contract(freshness_mode=FreshnessMode.MAX_AGE_SECONDS, max_age_seconds=31_536_001)


def test_contract_rejects_mismatched_freshness_fields() -> None:
    with pytest.raises(ContractInvalidError):
        contract(freshness_mode=FreshnessMode.MAX_AGE_SECONDS, max_age_seconds=None)
