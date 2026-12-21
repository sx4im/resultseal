"""Pure promotion rules.

``evaluate`` is a pure function: identical envelope, contract, payload, and
reference clock always produce an identical ``Evaluation``. It performs no
I/O, reads no environment, consults no wall clock (freshness uses the
injected ``ReferenceClock``), and cannot execute contract data.

The first matching rule decides. The order, truth states and reason codes
are part of the public contract in docs/specs/PROMOTION_RULES.md.

Sentinel rule: a not-found sentinel matches when the parsed payload equals
the sentinel string or is an object with a top-level value equal to it.

D12 convention: a sealed ``not_found`` claim keeps truth_state ``not_found``
(the observation classifies an explicit, provable absence); every other
sealed path reports truth_state ``sealed``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import groupby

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

# The host Unicode database varies by Python and browser release. Each zero
# starts a run of ten decimal digits (Unicode 18.0, category Nd).
_DECIMAL_ZEROS = (
    0x0030, 0x0660, 0x06F0, 0x07C0, 0x0966, 0x09E6, 0x0A66, 0x0AE6, 0x0B66,
    0x0BE6, 0x0C66, 0x0CE6, 0x0D66, 0x0DE6, 0x0E50, 0x0ED0, 0x0F20, 0x1040,
    0x1090, 0x17E0, 0x1810, 0x1946, 0x19D0, 0x1A80, 0x1A90, 0x1B50, 0x1BB0,
    0x1C40, 0x1C50, 0xA620, 0xA8D0, 0xA900, 0xA9D0, 0xA9F0, 0xAA50, 0xABF0,
    0xFF10, 0x104A0, 0x10D30, 0x10D40, 0x11066, 0x110F0, 0x11136, 0x111D0, 0x112F0,
    0x11450, 0x114D0, 0x11650, 0x116C0, 0x116D0, 0x116DA, 0x11730, 0x118E0, 0x11950,
    0x11BF0, 0x11C50, 0x11D50, 0x11DA0, 0x11DE0, 0x11F50, 0x16130, 0x16A60, 0x16AC0,
    0x16B50, 0x16D70, 0x1CCF0, 0x1D7CE, 0x1D7D8, 0x1D7E2, 0x1D7EC, 0x1D7F6, 0x1E140,
    0x1E2F0, 0x1E4F0, 0x1E5F1, 0x1E950, 0x1FBF0,
)
_VERSION_DIGITS = {
    chr(zero + digit): str(digit) for zero in _DECIMAL_ZEROS for digit in range(10)
}

_SEALED_CODES: tuple[str, ...] = ("SEALED_WITH_REQUIRED_EVIDENCE",)


@dataclass(frozen=True)
class ReferenceClock:
    """Injected notion of 'now'; must be timezone-aware."""

    now: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.now, datetime) or self.now.utcoffset() is None:
            raise InvalidArgumentError("ReferenceClock.now must be timezone-aware")


@dataclass(frozen=True)
class Evaluation:
    decision: Decision
    truth_state: TruthState
    reason_codes: tuple[str, ...]


def format_clock(now: datetime) -> str:
    """Preserve the exact UTC instant so a zero-second age limit works."""
    try:
        utc = now.astimezone(UTC)
    except OverflowError as exc:
        raise InvalidArgumentError("reference clock is outside the UTC datetime range") from exc
    return utc.isoformat().removesuffix("+00:00") + "Z"


def evaluate(
    envelope: ObservationEnvelope,
    payload: object,
    contract: Contract,
    clock: ReferenceClock,
) -> Evaluation:
    """Decide whether *payload* may support the contract's claim. Pure."""
    if envelope.transport_state in (TransportState.ATTEMPTED, TransportState.DISPATCHED):
        return Evaluation(Decision.BLOCKED, TruthState.UNKNOWN, ("NO_DISPATCH",))
    if envelope.transport_state is TransportState.TRANSPORT_ERROR:
        # Nothing was observed, so the truthful classification is unknown;
        # the failing layer is recorded via the reason code.
        return Evaluation(Decision.BLOCKED, TruthState.UNKNOWN, ("TRANSPORT_FAILED",))
    if envelope.truth_state is TruthState.PARSE_ERROR:
        return Evaluation(Decision.BLOCKED, TruthState.PARSE_ERROR, ("PARSE_FAILED",))
    if envelope.metadata.get("protocol_conflict") is True:
        # e.g. an MCP result carrying isError=true alongside success-shaped
        # content: the source contradicts itself, so nothing may be promoted.
        return Evaluation(
            Decision.BLOCKED, TruthState.UNKNOWN, ("PROTOCOL_CONFLICT",)
        )
    # A caller supplying a preclassified envelope cannot erase a blocking
    # observation simply by pairing it with a complete-looking payload.
    if envelope.truth_state in (
        TruthState.EMPTY,
        TruthState.PARTIAL,
        TruthState.STALE,
        TruthState.SOURCE_MISMATCH,
        TruthState.UNVERIFIED_EFFECT,
        TruthState.UNKNOWN,
    ):
        return Evaluation(Decision.BLOCKED, envelope.truth_state, ("SCHEMA_INVALID",))

    if unusable_payload(payload):
        return Evaluation(
            Decision.BLOCKED,
            TruthState.EMPTY,
            ("EMPTY_WITHOUT_NOT_FOUND_SENTINEL",),
        )
    if contract.claim_type is ClaimType.NOT_FOUND and not _sentinel_matched(
        payload, contract.not_found_sentinel
    ):
        return Evaluation(
            Decision.BLOCKED,
            TruthState.OBSERVED,
            ("EMPTY_WITHOUT_NOT_FOUND_SENTINEL",),
        )

    codes: list[str] = []
    if envelope.source_ref != contract.source_ref:
        codes.append("SOURCE_MISMATCH")
    if envelope.target_ref != contract.target_ref:
        codes.append("TARGET_MISMATCH")
    if codes:
        # Identity mismatches classify as source_mismatch (the only identity
        # truth state in the v1 vocabulary); the failing legs appear verbatim
        # in reason codes.
        return Evaluation(Decision.BLOCKED, TruthState.SOURCE_MISMATCH, tuple(codes))

    stale_reason = _freshness_failure(envelope, contract, clock)
    if stale_reason is not None:
        return stale_reason

    field_error = _field_error(envelope, payload, contract)
    if field_error is not None:
        return Evaluation(Decision.BLOCKED, TruthState.PARTIAL, (field_error,))

    if contract.claim_type.requires_effect_evidence and not envelope.evidence_refs:
        return Evaluation(
            Decision.BLOCKED, TruthState.UNVERIFIED_EFFECT, ("UNVERIFIED_EFFECT",)
        )

    if contract.claim_type is ClaimType.NOT_FOUND:
        return Evaluation(Decision.SEALED, TruthState.NOT_FOUND, _SEALED_CODES)
    return Evaluation(Decision.SEALED, TruthState.SEALED, _SEALED_CODES)


def _field_error(
    envelope: ObservationEnvelope, payload: object, contract: Contract
) -> str | None:
    fields = payload if isinstance(payload, dict) else {}
    required = (*contract.required_fields, *contract.non_empty_fields, *contract.required_values)
    # The MCP marker may contain the empty string, a valid JSON property name.
    if "missing_schema_fields" in envelope.metadata or any(name not in fields for name in required):
        return "MISSING_REQUIRED_FIELD"
    if any(unusable_payload(fields[name]) for name in contract.non_empty_fields):
        return "EMPTY_REQUIRED_FIELD"
    for name, expected in contract.required_values.items():
        actual = fields[name]
        # Python considers True == 1 and False == 0. JSON distinguishes them.
        if type(actual) is not type(expected) or actual != expected:
            return "REQUIRED_VALUE_MISMATCH"
    return None


def _version_runs(value: str) -> list[str]:
    runs = groupby(value, key=lambda char: char in _VERSION_DIGITS)
    return ["".join(run) for _, run in runs]


def _decimal_value(run: str) -> int:
    return int("".join(_VERSION_DIGITS[char] for char in run))


def natural_compare(left: str, right: str) -> int:
    """Natural ordering: digit runs compare numerically, text lexicographically.

    First differing run decides; a proper prefix orders before its extension;
    digit runs equal in value compare equal regardless of leading zeros.
    """
    left_runs = _version_runs(left)
    right_runs = _version_runs(right)
    for run_left, run_right in zip(left_runs, right_runs, strict=False):
        if run_left == run_right:
            continue
        if run_left[0] in _VERSION_DIGITS and run_right[0] in _VERSION_DIGITS:
            a, b = _decimal_value(run_left), _decimal_value(run_right)
            if a != b:
                return -1 if a < b else 1
        else:
            return -1 if run_left < run_right else 1
    if len(left_runs) != len(right_runs):
        return -1 if len(left_runs) < len(right_runs) else 1
    return 0


def unusable_payload(payload: object) -> bool:
    """Blank text and empty collections carry no evidence. Zero and false do."""
    if isinstance(payload, str):
        return not payload.strip()
    return payload is None or payload == {} or payload == []


def _sentinel_matched(payload: object, sentinel: str | None) -> bool:
    if sentinel is None:
        return False
    if payload == sentinel:
        return True
    return isinstance(payload, dict) and any(v == sentinel for v in payload.values())


def _freshness_failure(
    envelope: ObservationEnvelope, contract: Contract, clock: ReferenceClock
) -> Evaluation | None:
    if contract.freshness_mode is FreshnessMode.SOURCE_VERSION:
        if not envelope.source_version:
            return Evaluation(
                Decision.BLOCKED,
                TruthState.UNKNOWN,
                ("MISSING_REQUIRED_FIELD", "STALE_OBSERVATION"),
            )
        assert contract.min_source_version is not None  # guaranteed by Contract
        if natural_compare(envelope.source_version, contract.min_source_version) < 0:
            return Evaluation(
                Decision.BLOCKED, TruthState.STALE, ("STALE_OBSERVATION",)
            )
        return None
    if contract.freshness_mode is FreshnessMode.MAX_AGE_SECONDS:
        observed = _parse_timestamp(envelope.observed_at)
        if observed is None:
            return Evaluation(
                Decision.BLOCKED, TruthState.UNKNOWN, ("SCHEMA_INVALID",)
            )
        assert contract.max_age_seconds is not None  # guaranteed by Contract
        age = (clock.now - observed).total_seconds()
        if age < 0 or age > contract.max_age_seconds:
            return Evaluation(
                Decision.BLOCKED, TruthState.STALE, ("STALE_OBSERVATION",)
            )
    return None


# Limit the grammar before fromisoformat can normalize offset minutes or
# truncate fractions. Python 3.14 also rolls 24:00 into the following day.
_ISO_DATETIME = re.compile(
    r"""
    \d{4}(?:-\d{2}-\d{2}|\d{4})
    (?:
        [Tt ] (?:[01]\d|2[0-3])
        (?: :?\d{2} (?: :?\d{2} (?:[.,]\d{1,6}0*)? )? )?
        (?: Z | [+-]\d{2} (?::?[0-5]\d){0,2} )?
    )?
    """,
    re.ASCII | re.VERBOSE,
)


def parse_iso_datetime(value: str) -> datetime:
    """Accept calendar timestamps representable to the exact microsecond."""
    if not _ISO_DATETIME.fullmatch(value):
        raise ValueError("invalid ISO-8601 timestamp or unsupported precision")
    return datetime.fromisoformat(value)


def _parse_timestamp(value: str) -> datetime | None:
    """Only an offset-aware observation can be compared to the reference clock."""
    try:
        parsed = parse_iso_datetime(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed
