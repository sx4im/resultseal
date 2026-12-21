"""Phase 3 promotion-rule tests: one per precedence row, plus comparator."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from resultseal.errors import InvalidArgumentError
from resultseal.models import (
    ClaimType,
    Contract,
    Decision,
    FreshnessMode,
    ObservationEnvelope,
    TransportState,
    TruthState,
)
from resultseal.rules import ReferenceClock, evaluate, natural_compare

CLOCK = ReferenceClock(now=datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC))


def env(**overrides: object) -> ObservationEnvelope:
    base: dict[str, object] = {
        "observation_id": "obs-1",
        "tool_call_id": "call-1",
        "tool_name": "lookup_customer",
        "target_ref": "customer:42",
        "transport_state": TransportState.TRANSPORTED,
        "truth_state": TruthState.OBSERVED,
        "source_ref": "fixture://directory",
        "observed_at": "2026-08-21T10:00:00Z",
        "content_hash": "sha256:" + "0" * 64,
    }
    base.update(overrides)
    return ObservationEnvelope(**base)  # type: ignore[arg-type]


FULL = {"customer_id": "42", "name": "Ada", "email": "ada@example.test"}


def read_contract(**overrides: object) -> Contract:
    base: dict[str, object] = {
        "claim_type": ClaimType.READ_COMPLETE,
        "required_fields": ("customer_id", "name", "email"),
        "freshness_mode": FreshnessMode.SOURCE_VERSION,
        "max_age_seconds": None,
        "min_source_version": "revision-17",
        "source_ref": "fixture://directory",
        "target_ref": "customer:42",
    }
    base.update(overrides)
    return Contract(**base)  # type: ignore[arg-type]


def test_no_dispatch_blocks_even_with_perfect_payload() -> None:
    result = evaluate(env(transport_state=TransportState.ATTEMPTED), FULL, read_contract(), CLOCK)
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is TruthState.UNKNOWN
    assert result.reason_codes == ("NO_DISPATCH",)


def test_dispatched_transport_state_blocks() -> None:
    result = evaluate(
        env(transport_state=TransportState.DISPATCHED),
        FULL,
        read_contract(),
        CLOCK,
    )
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is TruthState.UNKNOWN
    assert result.reason_codes == ("NO_DISPATCH",)


def test_transport_error_blocks() -> None:
    result = evaluate(
        env(transport_state=TransportState.TRANSPORT_ERROR), None, read_contract(), CLOCK
    )
    assert result.truth_state is TruthState.UNKNOWN
    assert result.reason_codes == ("TRANSPORT_FAILED",)


def test_parse_error_blocks() -> None:
    result = evaluate(env(truth_state=TruthState.PARSE_ERROR), None, read_contract(), CLOCK)
    assert result.truth_state is TruthState.PARSE_ERROR
    assert result.reason_codes == ("PARSE_FAILED",)


@pytest.mark.parametrize(
    "state",
    [
        TruthState.EMPTY,
        TruthState.PARTIAL,
        TruthState.STALE,
        TruthState.SOURCE_MISMATCH,
        TruthState.UNVERIFIED_EFFECT,
        TruthState.UNKNOWN,
    ],
)
def test_complete_payload_cannot_reverse_a_blocking_state(state: TruthState) -> None:
    blocked = env(source_version="revision-17", truth_state=state)
    result = evaluate(blocked, FULL, read_contract(), CLOCK)
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is state


def test_superscript_digits_are_text_in_source_versions() -> None:
    assert natural_compare("²", "2") == 1
    assert natural_compare("²", "³") == -1


def test_protocol_conflict_blocks() -> None:
    result = evaluate(
        env(metadata={"protocol_conflict": True}), FULL, read_contract(), CLOCK
    )
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is TruthState.UNKNOWN
    assert result.reason_codes == ("PROTOCOL_CONFLICT",)


@pytest.mark.parametrize("payload", [None, "", {}, []])
def test_empty_payload_without_sentinel_blocks(payload: object) -> None:
    result = evaluate(env(), payload, read_contract(), CLOCK)
    assert result.truth_state is TruthState.EMPTY
    assert result.reason_codes == ("EMPTY_WITHOUT_NOT_FOUND_SENTINEL",)
    assert result.decision is Decision.BLOCKED


def test_empty_is_never_not_found() -> None:
    contract = read_contract(
        claim_type=ClaimType.NOT_FOUND,
        required_fields=(),
        not_found_sentinel="NOT_FOUND",
    )
    result = evaluate(env(), "", contract, CLOCK)
    assert result.truth_state is TruthState.EMPTY
    assert result.decision is Decision.BLOCKED


def test_not_found_claim_with_found_payload_blocks() -> None:
    contract = read_contract(
        claim_type=ClaimType.NOT_FOUND,
        required_fields=(),
        freshness_mode=FreshnessMode.NOT_REQUIRED,
        min_source_version=None,
        not_found_sentinel="DOES_NOT_EXIST",
    )
    payload = {"customer_id": "42", "name": "Ada Lovelace", "status": "ACTIVE"}
    result = evaluate(env(), payload, contract, CLOCK)
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is TruthState.OBSERVED
    assert result.reason_codes == ("EMPTY_WITHOUT_NOT_FOUND_SENTINEL",)


def test_explicit_sentinel_seals_not_found() -> None:
    contract = read_contract(
        claim_type=ClaimType.NOT_FOUND,
        required_fields=(),
        freshness_mode=FreshnessMode.NOT_REQUIRED,
        min_source_version=None,
        not_found_sentinel="NOT_FOUND",
    )
    result = evaluate(env(), {"status": "NOT_FOUND"}, contract, CLOCK)
    assert result.decision is Decision.SEALED
    assert result.truth_state is TruthState.NOT_FOUND
    assert result.reason_codes == ("SEALED_WITH_REQUIRED_EVIDENCE",)


def test_sentinel_exact_string_payload_seals() -> None:
    contract = read_contract(
        claim_type=ClaimType.NOT_FOUND,
        required_fields=(),
        freshness_mode=FreshnessMode.NOT_REQUIRED,
        min_source_version=None,
        not_found_sentinel="NOT_FOUND",
    )
    result = evaluate(env(), "NOT_FOUND", contract, CLOCK)
    assert result.decision is Decision.SEALED


def test_sentinel_without_contract_sentinel_falls_through_to_completeness() -> None:
    result = evaluate(
        env(source_version="revision-17"),
        {"status": "NOT_FOUND"},
        read_contract(),
        CLOCK,
    )
    assert result.truth_state is TruthState.PARTIAL
    assert result.reason_codes == ("MISSING_REQUIRED_FIELD",)


def test_source_mismatch_blocks() -> None:
    contract = read_contract(source_ref="fixture://other")
    result = evaluate(env(), FULL, contract, CLOCK)
    assert result.truth_state is TruthState.SOURCE_MISMATCH
    assert result.reason_codes == ("SOURCE_MISMATCH",)


def test_target_mismatch_blocks() -> None:
    contract = read_contract(target_ref="customer:99")
    result = evaluate(env(), FULL, contract, CLOCK)
    assert result.truth_state is TruthState.SOURCE_MISMATCH
    assert result.reason_codes == ("TARGET_MISMATCH",)


def test_double_mismatch_reports_both_codes() -> None:
    contract = read_contract(source_ref="fixture://other", target_ref="customer:99")
    result = evaluate(env(), FULL, contract, CLOCK)
    assert result.reason_codes == ("SOURCE_MISMATCH", "TARGET_MISMATCH")
    assert result.truth_state is TruthState.SOURCE_MISMATCH


def test_stale_takes_precedence_over_partial() -> None:
    result = evaluate(
        env(source_version="revision-1"),
        {"customer_id": "42", "name": "Ada"},
        read_contract(),
        CLOCK,
    )
    assert result.truth_state is TruthState.STALE
    assert result.reason_codes == ("STALE_OBSERVATION",)


def test_missing_source_version_is_unknown() -> None:
    result = evaluate(env(source_version=None), FULL, read_contract(), CLOCK)
    assert result.truth_state is TruthState.UNKNOWN
    assert result.reason_codes == ("MISSING_REQUIRED_FIELD", "STALE_OBSERVATION")


def test_equal_source_version_seals() -> None:
    result = evaluate(env(source_version="revision-17"), FULL, read_contract(), CLOCK)
    assert result.decision is Decision.SEALED
    assert result.truth_state is TruthState.SEALED
    assert result.reason_codes == ("SEALED_WITH_REQUIRED_EVIDENCE",)


def test_partial_blocks_with_missing_required_field() -> None:
    result = evaluate(
        env(source_version="revision-17"), {"customer_id": "42"}, read_contract(), CLOCK
    )
    assert result.truth_state is TruthState.PARTIAL
    assert result.reason_codes == ("MISSING_REQUIRED_FIELD",)


def test_non_dict_payload_with_required_fields_is_partial() -> None:
    result = evaluate(env(source_version="revision-17"), "just text", read_contract(), CLOCK)
    assert result.truth_state is TruthState.PARTIAL


@pytest.mark.parametrize("value", [None, "", "  \t", [], {}])
def test_non_empty_fields_are_stricter_than_presence(value: object) -> None:
    observation = env(source_version="revision-17")
    payload = {"data": value}
    presence = read_contract(required_fields=("data",))
    assert evaluate(observation, payload, presence, CLOCK).decision is Decision.SEALED
    strict = read_contract(required_fields=(), non_empty_fields=("data",))
    result = evaluate(observation, payload, strict, CLOCK)
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is TruthState.PARTIAL
    assert result.reason_codes == ("EMPTY_REQUIRED_FIELD",)


@pytest.mark.parametrize("value", [False, 0, "0", [None], {"id": None}])
def test_non_empty_fields_check_only_top_level_values(value: object) -> None:
    contract = read_contract(required_fields=(), non_empty_fields=("customer.id",))
    result = evaluate(env(source_version="revision-17"), {"customer.id": value}, contract, CLOCK)
    assert result.decision is Decision.SEALED


@pytest.mark.parametrize(
    "expected, actual",
    [
        (True, 1),
        (False, 0),
        (True, "true"),
        ("true", True),
        ("done", "Done"),
        ("done", "done "),
        (False, None),
        (True, False),
        ("done", {}),
    ],
)
def test_required_values_match_exactly(expected: bool | str, actual: object) -> None:
    contract = read_contract(required_fields=(), required_values={"status": expected})
    result = evaluate(env(source_version="revision-17"), {"status": actual}, contract, CLOCK)
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is TruthState.PARTIAL
    assert result.reason_codes == ("REQUIRED_VALUE_MISMATCH",)


def test_field_checks_follow_freshness_and_precede_effect_evidence() -> None:
    contract = read_contract(
        claim_type=ClaimType.TASK_COMPLETE,
        required_fields=(),
        non_empty_fields=("data",),
        required_values={"status": "done", "more": False},
    )
    fresh = env(source_version="revision-17")
    stale = env(source_version="revision-1")
    assert evaluate(stale, {"data": []}, contract, CLOCK).truth_state is TruthState.STALE
    for payload, reason in [
        ("text", "MISSING_REQUIRED_FIELD"),
        ({"status": "pending", "more": True}, "MISSING_REQUIRED_FIELD"),
        ({"data": [], "status": "pending"}, "MISSING_REQUIRED_FIELD"),
        ({"data": [], "status": "pending", "more": True}, "EMPTY_REQUIRED_FIELD"),
        ({"data": [1], "status": "pending", "more": False}, "REQUIRED_VALUE_MISMATCH"),
        ({"data": [1], "status": "done", "more": True}, "REQUIRED_VALUE_MISMATCH"),
        ({"data": [1], "status": "done", "more": False}, "UNVERIFIED_EFFECT"),
    ]:
        assert evaluate(fresh, payload, contract, CLOCK).reason_codes == (reason,)
    verified = env(source_version="revision-17", evidence_refs=("readback:job",))
    complete = {"data": [1], "status": "done", "more": False}
    assert evaluate(verified, complete, contract, CLOCK).decision is Decision.SEALED


@pytest.mark.parametrize("claim_type", [ClaimType.EFFECT_OBSERVED, ClaimType.TASK_COMPLETE])
def test_effect_claim_needs_evidence_outside_the_payload(claim_type: ClaimType) -> None:
    contract = read_contract(
        claim_type=claim_type,
        required_fields=("status",),
        freshness_mode=FreshnessMode.NOT_REQUIRED,
        min_source_version=None,
    )
    payload = {"status": "pending", "evidence_refs": ["self-reported"]}
    result = evaluate(env(), payload, contract, CLOCK)
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is TruthState.UNVERIFIED_EFFECT
    assert result.reason_codes == ("UNVERIFIED_EFFECT",)


def test_missing_field_takes_precedence_over_missing_evidence() -> None:
    contract = read_contract(claim_type=ClaimType.TASK_COMPLETE, required_fields=("status",))
    result = evaluate(env(source_version="revision-17"), {"id": 42}, contract, CLOCK)
    assert result.truth_state is TruthState.PARTIAL
    assert result.reason_codes == ("MISSING_REQUIRED_FIELD",)


@pytest.mark.parametrize("claim_type", [ClaimType.EFFECT_OBSERVED, ClaimType.TASK_COMPLETE])
def test_effect_with_evidence_seals(claim_type: ClaimType) -> None:
    contract = read_contract(
        claim_type=claim_type,
        required_fields=("status",),
        freshness_mode=FreshnessMode.NOT_REQUIRED,
        min_source_version=None,
        effect_evidence_required=True,
    )
    result = evaluate(
        env(evidence_refs=("readback:customer:42",)), {"status": "updated"}, contract, CLOCK
    )
    assert result.decision is Decision.SEALED


def test_task_complete_without_evidence_blocks() -> None:
    contract = read_contract(
        claim_type=ClaimType.TASK_COMPLETE,
        required_fields=(),
        freshness_mode=FreshnessMode.NOT_REQUIRED,
        min_source_version=None,
        effect_evidence_required=True,
    )
    result = evaluate(env(), {"ok": True}, contract, CLOCK)
    assert result.truth_state is TruthState.UNVERIFIED_EFFECT


def test_max_age_stale_blocks() -> None:
    contract = read_contract(
        freshness_mode=FreshnessMode.MAX_AGE_SECONDS,
        min_source_version=None,
        max_age_seconds=600,
    )
    result = evaluate(env(observed_at="2026-08-21T09:00:00Z"), FULL, contract, CLOCK)
    assert result.truth_state is TruthState.STALE


def test_future_timestamp_fails_freshness() -> None:
    contract = read_contract(
        freshness_mode=FreshnessMode.MAX_AGE_SECONDS,
        max_age_seconds=60,
        min_source_version=None,
    )
    # observed_at is in the future relative to CLOCK (2026-08-21T12:00:00Z)
    future_env = env(observed_at="2026-08-21T12:05:00Z")
    result = evaluate(future_env, FULL, contract, CLOCK)
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is TruthState.STALE
    assert result.reason_codes == ("STALE_OBSERVATION",)


@pytest.mark.parametrize(
    "observed_at",
    [
        "2026-08-21T10:00:00Z",
        "2026-08-21T15:07:00+03:07",
        "2026-08-21T08:53:00-0307",
        "2026-08-21T15:00:00+03",
        "2026-08-21T15:07:01+03:07:01",
        "20260821T150701+030701",
        "2026-08-21 12:00:00.000000000Z",
        "2026-08-21T00:00:00-12:00",
    ],
)
def test_max_age_fresh_seals(observed_at: str) -> None:
    contract = read_contract(
        freshness_mode=FreshnessMode.MAX_AGE_SECONDS,
        min_source_version=None,
        max_age_seconds=7200,
    )
    result = evaluate(env(observed_at=observed_at), FULL, contract, CLOCK)
    assert result.decision is Decision.SEALED


@pytest.mark.parametrize(
    "observed_at",
    [
        "not-a-timestamp",
        "2026-08-21T09:00:00",
        "2026-08-20T24:00:00-12:00",
        "20260820T240000-1200",
        "2026-08-20T24Z",
        "2026-08-21T15:07:00+02:67",
        "2026-08-21T08:53:00-02:67",
        "2026-08-21T15:07:00+0267",
        "2026-08-21T15:07:00+03:06:60",
        "2026-08-21T15:07:00+026700.00",
        "2026-08-21T13:15:00+00:75\x00",
        "2026-08-21T12:00:00-00:00:00.5",
        "2026-08-21T12:00:00.0000009Z",
        "2026-08-21T12:00:00,1234567+00:00",
        "2026-08-21\x0012:00:00Z",
        "2026-08-21T12:00.5Z",
    ],
)
def test_invalid_observed_at_with_max_age_is_unknown(observed_at: str) -> None:
    contract = read_contract(
        freshness_mode=FreshnessMode.MAX_AGE_SECONDS,
        min_source_version=None,
        max_age_seconds=600,
    )
    result = evaluate(env(observed_at=observed_at), FULL, contract, CLOCK)
    assert result.decision is Decision.BLOCKED
    assert result.truth_state is TruthState.UNKNOWN
    assert "SCHEMA_INVALID" in result.reason_codes


def test_not_required_freshness_ignores_version() -> None:
    contract = read_contract(
        freshness_mode=FreshnessMode.NOT_REQUIRED, min_source_version=None
    )
    result = evaluate(env(source_version=None), FULL, contract, CLOCK)
    assert result.decision is Decision.SEALED


def test_evaluation_deterministic() -> None:
    first = evaluate(env(), FULL, read_contract(), CLOCK)
    second = evaluate(env(), FULL, read_contract(), CLOCK)
    assert first == second


def test_naive_clock_rejected() -> None:
    with pytest.raises(InvalidArgumentError):
        ReferenceClock(now=datetime(2026, 8, 21, 12, 0, 0))


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("revision-1", "revision-17", -1),
        ("revision-9", "revision-17", -1),
        ("revision-17", "revision-17", 0),
        ("revision-2", "revision-10", -1),
        ("v2", "v10", -1),
        ("revision-1", "revision-1-extra", -1),
        ("revision-17", "revision-1", 1),
        ("1", "01", 0),
        ("text-2", "10", 1),
        ("rev\U00011f59", "rev10", -1),  # Kawi nine
        ("rev\U00010d49", "rev10", -1),  # Garay nine
        ("rev\U00011de9", "rev10", -1),  # Tolong Siki nine
        ("rev\U000116da0\U0001e5fa", "rev9", 0),
        ("v" + "9" * 255, "v" + "９" * 255, 0),
        ("A", "٩", -1),
    ],
)
def test_natural_compare(left: str, right: str, expected: int) -> None:
    assert natural_compare(left, right) == expected
    assert natural_compare(right, left) == -expected
