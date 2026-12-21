"""Phase 2 canonicalization tests: stable bytes, hashes, fingerprints."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, date, datetime
from typing import cast

import pytest

from resultseal.canonical import canonical_json, content_hash, decision_fingerprint
from resultseal.errors import SchemaInvalidError
from resultseal.models import JsonValue

_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def test_key_order_independence() -> None:
    assert canonical_json({"a": 1, "b": 2}) == canonical_json({"b": 2, "a": 1})


def test_nested_key_order_independence() -> None:
    left: JsonValue = {"outer": {"x": 1, "y": 2}, "list": [{"p": 1, "q": 2}]}
    right: JsonValue = {"list": [{"q": 2, "p": 1}], "outer": {"y": 2, "x": 1}}
    assert canonical_json(left) == canonical_json(right)


def test_stable_across_runs() -> None:
    payload: JsonValue = {"k": [1, 2, {"z": "é", "a": None}], "n": 3}
    assert canonical_json(payload) == canonical_json(payload)


def test_unicode_encoded_as_utf8() -> None:
    assert "é".encode() in canonical_json({"u": "é"})


@pytest.mark.parametrize("payload", [{"u": "\ud800"}, {"\udfff": "value"}])
def test_invalid_unicode_has_a_stable_schema_error(payload: dict[str, JsonValue]) -> None:
    with pytest.raises(SchemaInvalidError):
        canonical_json(payload)


def test_no_insignificant_whitespace() -> None:
    assert canonical_json({"a": 1, "b": [1, 2]}) == b'{"a":1,"b":[1,2]}'


def test_nan_rejected() -> None:
    with pytest.raises(SchemaInvalidError):
        canonical_json({"a": float("nan")})


def test_non_string_keys_rejected() -> None:
    with pytest.raises(SchemaInvalidError):
        canonical_json({1: "a"})  # type: ignore[dict-item]


def test_content_hash_format_and_stability() -> None:
    first = content_hash({"a": 1})
    assert _SHA256_RE.fullmatch(first)
    assert first == content_hash({"a": 1})
    assert first == "sha256:" + hashlib.sha256(b'{"a":1}').hexdigest()


def test_content_hash_sensitive_to_content() -> None:
    assert content_hash({"a": 1}) != content_hash({"a": 2})


def test_fingerprint_excludes_itself() -> None:
    record = {"decision": "sealed", "truth_state": "sealed"}
    with_self = dict(record, deterministic_fingerprint="sha256:" + "f" * 64)
    assert decision_fingerprint(with_self) == decision_fingerprint(record)
    assert _SHA256_RE.fullmatch(decision_fingerprint(record))


def test_negative_zero_canonical_hash_identity() -> None:
    hash_pos = content_hash({"val": 0.0})
    hash_neg = content_hash({"val": -0.0})
    assert canonical_json({"val": -0.0}) == b'{"val":0.0}'
    assert hash_neg == hash_pos


def _yaml_timestamp(value: date) -> JsonValue:
    # PyYAML can supply native dates and datetimes before canonicalization converts them.
    return cast(JsonValue, value)


def test_date_renders_as_iso8601() -> None:
    assert canonical_json({"d": _yaml_timestamp(date(2026, 1, 1))}) == b'{"d":"2026-01-01"}'


def test_datetime_renders_as_iso8601() -> None:
    naive = _yaml_timestamp(datetime(2026, 1, 1, 12, 30, 45))
    assert canonical_json({"d": naive}) == b'{"d":"2026-01-01T12:30:45"}'


def test_aware_datetime_keeps_offset() -> None:
    aware = _yaml_timestamp(datetime(2026, 1, 1, 12, 30, 45, tzinfo=UTC))
    assert canonical_json({"d": aware}) == b'{"d":"2026-01-01T12:30:45+00:00"}'


def test_nested_dates_hash_deterministically() -> None:
    first = _yaml_timestamp(date(2026, 1, 1))
    second = _yaml_timestamp(date(2026, 1, 2))
    left: JsonValue = {"rows": [{"observed_on": first}, {"observed_on": second}]}
    right: JsonValue = {"rows": [{"observed_on": second}, {"observed_on": first}]}
    assert content_hash(left) != content_hash(right)
    assert content_hash(left) == content_hash(left)
