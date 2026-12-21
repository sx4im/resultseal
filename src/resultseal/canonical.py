"""Canonical JSON serialization and deterministic hashes.

Canonical form: UTF-8, recursively sorted object keys, ``,``/``:`` separators,
no insignificant whitespace, non-ASCII preserved, integers untouched, NaN/Inf
and non-string object keys rejected. Dates, datetimes and times render as
ISO 8601 strings, preserving any supplied offset.
``deterministic_fingerprint`` is defined over a decision record that excludes
the fingerprint field itself (decision D6).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import date, time

from resultseal.errors import SchemaInvalidError
from resultseal.models import JsonValue

FINGERPRINT_KEY = "deterministic_fingerprint"


def canonical_json(obj: JsonValue) -> bytes:
    """Serialize to canonical bytes or raise SchemaInvalidError."""
    normalized = to_json_value(obj, canonical_zero=True)
    try:
        text = json.dumps(
            normalized,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        return text.encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise SchemaInvalidError(
            "value is not canonically serializable", detail=str(exc)
        ) from exc


def content_hash(obj: JsonValue) -> str:
    """``sha256:<hex>`` over the canonical serialization of *obj*."""
    digest = hashlib.sha256(canonical_json(obj)).hexdigest()
    return f"sha256:{digest}"


def decision_fingerprint(record: Mapping[str, JsonValue]) -> str:
    """``sha256:<hex>`` over the record minus its own fingerprint field."""
    trimmed = {k: v for k, v in record.items() if k != FINGERPRINT_KEY}
    return content_hash(trimmed)


def to_json_value(obj: object, *, canonical_zero: bool = False) -> JsonValue:
    """Render temporal values as strings. Only canonical records fold negative zero."""
    if isinstance(obj, (date, time)):
        return obj.isoformat()
    if canonical_zero and isinstance(obj, float) and obj == 0.0:
        return 0.0
    if isinstance(obj, dict):
        result: dict[str, JsonValue] = {}
        for key, value in obj.items():
            if not isinstance(key, str):
                raise SchemaInvalidError(
                    "object keys must be strings", detail=repr(key)[:80]
                )
            result[key] = to_json_value(value, canonical_zero=canonical_zero)
        return result
    if isinstance(obj, list):
        return [to_json_value(item, canonical_zero=canonical_zero) for item in obj]
    if obj is None or isinstance(obj, (str, int, float)):
        return obj
    raise SchemaInvalidError("unsupported value in input document")
