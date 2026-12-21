"""Adapters translating raw tool-result shapes into observation envelopes.

Adapters establish structural facts only. HTTP 2xx establishes ``transported``
— never completeness, not-found, or a seal. Zero exit codes establish process
completion only. An empty structured object is never not-found. Adapters are
deterministic, bounded, side-effect-free: they accept values, never URLs to
fetch, and never execute returned strings.

Envelope identity defaults (D11): caller-provided ids win; otherwise
``obs-<12hex>`` / ``call-<12hex>`` are derived from the payload content hash.
``observed_at`` falls back to the injected clock only when absent (D25).
``kind`` selects the adapter explicitly, or is inferred: mcp
(protocol fields or a content-block result) -> stdio (exit_code/stdout/stderr)
-> http_json (status_code) -> json.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Generic, TypeVar, cast

from resultseal.canonical import content_hash
from resultseal.errors import LimitExceededError, ParseFailedError, SchemaInvalidError
from resultseal.limits import Limits, check_size
from resultseal.models import JsonScalar, JsonValue, ObservationEnvelope, TransportState, TruthState
from resultseal.rules import ReferenceClock, format_clock
from resultseal.safeio import load_json, load_yaml, parse_json_body

_KINDS = frozenset({"http_json", "json", "yaml", "mcp", "stdio", "claim_only"})

ENVELOPE_KEYS = frozenset(
    {
        "kind",
        "tool_name",
        "source_ref",
        "target_ref",
        "observation_id",
        "tool_call_id",
        "observed_at",
        "evidence_refs",
        "source_version",
        "metadata",
    }
)
_MCP_KEYS = ("structuredContent", "isError", "outputSchema", "resultType")
_MCP_CONTENT_KEYS = ENVELOPE_KEYS | {
    "content",
    "text",
    "_meta",
    "result_type",
    "structured_content",
    "is_error",
    "output_schema",
}
_STDIO_KEYS = ("exit_code", "stdout", "stderr")
_Value = TypeVar("_Value")
_AdapterInput = Mapping[str, _Value] | Mapping[object, _Value]


@dataclass(frozen=True)
class Normalization:
    envelope: ObservationEnvelope
    payload: object


def looks_like_mcp(raw: _AdapterInput[object]) -> bool:
    """A bare content array is ambiguous unless the rest looks like a tool result."""
    if any(key in raw for key in _MCP_KEYS):
        return True
    content = raw.get("content")
    return (
        isinstance(content, list)
        and set(raw) <= _MCP_CONTENT_KEYS
        and all(isinstance(block, dict) and isinstance(block.get("type"), str) for block in content)
    )


def infer_kind(raw: Mapping[str, JsonValue]) -> str:
    explicit = raw.get("kind")
    if explicit is not None:
        if not isinstance(explicit, str) or explicit not in _KINDS:
            raise SchemaInvalidError("unknown input kind", detail=repr(explicit)[:80])
        return explicit
    if looks_like_mcp(raw):
        return "mcp"
    if any(key in raw for key in _STDIO_KEYS):
        return "stdio"
    if "status_code" in raw:
        return "http_json"
    return "json"


def prepare_payload(raw: Mapping[str, JsonValue]) -> object:
    """Parse the nested YAML document text of a ``kind: yaml`` input.

    Nested payloads are always parsed under the package-default ``Limits``;
    caller-supplied limit regimes govern the outer document only.
    """
    value = raw.get("value")
    if not isinstance(value, str):
        raise SchemaInvalidError("yaml inputs require a string 'value'")
    return load_yaml(value.encode("utf-8"), Limits())


def normalize(
    raw: Mapping[str, JsonValue],
    clock: ReferenceClock,
) -> Normalization:
    kind = infer_kind(raw)
    handler = {
        "http_json": _normalize_http,
        "json": _normalize_json,
        "yaml": _normalize_yaml,
        "mcp": _normalize_mcp,
        "stdio": _normalize_stdio,
        "claim_only": _normalize_claim_only,
    }[kind]
    return handler(raw, clock)


def http_target(raw: _AdapterInput[_Value]) -> _Value | None:
    """Resolve HTTP target aliases without hiding contradictory response evidence."""
    if "response_target" in raw:
        if "target_ref" in raw and raw["target_ref"] != raw["response_target"]:
            raise SchemaInvalidError("target_ref conflicts with response_target")
        return raw["response_target"]
    return raw.get("target_ref", raw.get("request_target"))


def _normalize_http(
    raw: Mapping[str, JsonValue], clock: ReferenceClock
) -> Normalization:
    status = raw.get("status_code")
    if isinstance(status, bool) or not isinstance(status, int):
        raise SchemaInvalidError("status_code must be an integer")
    raw = {**raw, "target_ref": http_target(raw)}
    body = raw.get("body")
    if 200 <= status < 400:
        transport = TransportState.TRANSPORTED
        payload, parse_failed = _parse_body(body)
        truth = TruthState.PARSE_ERROR if parse_failed else TruthState.OBSERVED
    else:
        transport = TransportState.TRANSPORT_ERROR
        payload, truth = None, TruthState.UNKNOWN
    envelope = _envelope(
        raw,
        clock,
        transport_state=transport,
        truth_state=truth,
        content_source=body,
    )
    return Normalization(envelope, payload)


def _normalize_json(
    raw: Mapping[str, JsonValue], clock: ReferenceClock
) -> Normalization:
    body = raw.get("body")
    payload, parse_failed = _parse_body(body)
    truth = TruthState.PARSE_ERROR if parse_failed else TruthState.OBSERVED
    envelope = _envelope(
        raw,
        clock,
        transport_state=TransportState.TRANSPORTED,
        truth_state=truth,
        content_source=body,
    )
    return Normalization(envelope, payload)


def _normalize_yaml(
    raw: Mapping[str, JsonValue], clock: ReferenceClock
) -> Normalization:
    # prepare_payload runs the nested document through safeio: unsafe tags
    # raise UnsafeInputError here, before any evaluation happens.
    payload = prepare_payload(raw)
    envelope = _envelope(
        raw,
        clock,
        transport_state=TransportState.TRANSPORTED,
        truth_state=TruthState.OBSERVED,
        content_source=raw.get("value"),
    )
    return Normalization(envelope, payload)


@dataclass(frozen=True)
class _MCPFields(Generic[_Value]):
    structured: _Value | None
    text: str | None
    output_schema: object
    is_error: bool
    result_type: str | None

    @property
    def protocol_conflict(self) -> bool:
        return self.is_error or self.result_type not in (None, "complete")

    def payload(self) -> _Value | JsonValue:
        if self.structured is not None:
            return self.structured
        if self.protocol_conflict or self.text is None:
            return self.text
        return parse_mcp_text(self.text)


def mcp_fields(
    raw: _AdapterInput[_Value], *, default_schema: object, sdk_blocks: bool = False
) -> _MCPFields[_Value]:
    """Resolve SDK aliases without letting one field mask another."""
    if "structuredContent" in raw and "structured_content" in raw:
        raise SchemaInvalidError("supply only one of structuredContent and structured_content")
    if "outputSchema" in raw and "output_schema" in raw:
        raise SchemaInvalidError("supply only one of outputSchema and output_schema")
    flags = raw.get("isError", False), raw.get("is_error", False)
    if not all(isinstance(flag, bool) for flag in flags):
        raise SchemaInvalidError("MCP isError must be a boolean")
    return _MCPFields(
        structured=raw.get("structuredContent", raw.get("structured_content")),
        text=_mcp_text(raw, sdk_blocks=sdk_blocks),
        output_schema=raw.get("outputSchema", raw.get("output_schema", default_schema)),
        is_error=any(flags),
        result_type=_mcp_result_type(raw),
    )


def _mcp_result_type(raw: _AdapterInput[object]) -> str | None:
    """Either spelling can indicate an unfinished call. A legacy result may omit both."""
    result_type = None
    for key in ("resultType", "result_type"):
        if key not in raw:
            continue
        value = raw[key]
        if not isinstance(value, str):
            raise SchemaInvalidError("MCP resultType must be a string")
        if result_type in (None, "complete"):
            result_type = value
    return result_type


def _mcp_text(raw: _AdapterInput[object], *, sdk_blocks: bool) -> str | None:
    """Validate every supplied block even when structured data or flat text wins."""
    content = raw.get("content", [])
    if not isinstance(content, list) and not (sdk_blocks and isinstance(content, tuple)):
        raise SchemaInvalidError("MCP content must be an array of blocks")
    limits = Limits()
    if sdk_blocks and len(content) > limits.max_nodes:
        raise LimitExceededError(f"MCP content exceeds {limits.max_nodes} blocks")
    parts: list[str] = []
    for block in content:
        text = _mcp_block_text(block, sdk_blocks=sdk_blocks)
        if text is not None:
            parts.append(text)
    if sdk_blocks and parts:
        _check_sdk_text_size(parts, limits)
    if "text" in raw:
        flat = raw["text"]
        if not isinstance(flat, str):
            raise SchemaInvalidError("MCP text must be a string")
        return flat
    return "\n".join(parts) if parts else None


def _mcp_block_text(block: object, *, sdk_blocks: bool) -> str | None:
    if isinstance(block, Mapping):
        kind, text = block.get("type"), block.get("text")
    elif sdk_blocks:
        kind, text = getattr(block, "type", None), getattr(block, "text", None)
    else:
        raise SchemaInvalidError("MCP content blocks must be objects")
    if not isinstance(kind, str) or not kind.strip():
        raise SchemaInvalidError("MCP content block type must be a nonblank string")
    if kind != "text":
        return None
    if not isinstance(text, str):
        raise SchemaInvalidError("MCP text content blocks require a string text field")
    return text


def _check_sdk_text_size(parts: list[str], limits: Limits) -> None:
    """SDK results bypass the bounded file reader. Check before encoding and joining."""
    separators = len(parts) - 1
    check_size(separators + sum(map(len, parts)), limits)
    try:
        size = sum(len(part.encode("utf-8")) for part in parts)
    except UnicodeEncodeError as exc:
        raise SchemaInvalidError("MCP text must be valid UTF-8") from exc
    check_size(separators + size, limits)


def parse_mcp_text(text: str) -> JsonValue:
    """Decode a serialized object or array without treating broken JSON as plain text."""
    if not text.lstrip().startswith(("{", "[")):
        return text
    return parse_json_body(text)


def _normalize_mcp(
    raw: Mapping[str, JsonValue], clock: ReferenceClock
) -> Normalization:
    fields = mcp_fields(raw, default_schema={})
    payload = fields.payload()
    metadata_extra: dict[str, JsonScalar] = {}
    if fields.protocol_conflict:
        metadata_extra["protocol_conflict"] = True
    missing = missing_schema_fields(fields.output_schema, payload)
    if missing:
        metadata_extra["missing_schema_fields"] = ",".join(missing)
    envelope = _envelope(
        raw,
        clock,
        transport_state=TransportState.TRANSPORTED,
        truth_state=TruthState.OBSERVED,
        content_source=payload,
        metadata_extra=metadata_extra,
    )
    return Normalization(envelope, payload)


def _normalize_stdio(
    raw: Mapping[str, JsonValue], clock: ReferenceClock
) -> Normalization:
    exit_code = raw.get("exit_code")
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise SchemaInvalidError("exit_code must be an integer")
    stdout = raw.get("stdout")
    command = raw.get("command")
    metadata_extra: dict[str, JsonScalar] = {}
    if isinstance(command, str):
        metadata_extra["command"] = command
    if exit_code != 0:
        envelope = _envelope(
            raw,
            clock,
            transport_state=TransportState.TRANSPORT_ERROR,
            truth_state=TruthState.UNKNOWN,
            content_source=stdout,
            metadata_extra=metadata_extra,
        )
        return Normalization(envelope, None)
    output_format = raw.get("output_format")
    if output_format == "json" and isinstance(stdout, str):
        payload, parse_failed = _parse_body(stdout)
        truth = TruthState.PARSE_ERROR if parse_failed else TruthState.OBSERVED
    else:
        payload = stdout if isinstance(stdout, (str, dict, list)) and stdout != "" else None
        truth = TruthState.OBSERVED
    envelope = _envelope(
        raw,
        clock,
        transport_state=TransportState.TRANSPORTED,
        truth_state=truth,
        content_source=stdout,
        metadata_extra=metadata_extra,
    )
    return Normalization(envelope, payload)


def _normalize_claim_only(
    raw: Mapping[str, JsonValue], clock: ReferenceClock
) -> Normalization:
    claim = raw.get("claim")
    metadata_extra: dict[str, JsonScalar] = {}
    if isinstance(claim, str):
        metadata_extra["claimed_text"] = claim[:200]
    envelope = _envelope(
        raw,
        clock,
        transport_state=TransportState.ATTEMPTED,
        truth_state=TruthState.UNKNOWN,
        content_source=claim,
        metadata_extra=metadata_extra,
        default_source_ref="local://claim",
        default_target_ref="unknown-target",
    )
    return Normalization(envelope, None)


def missing_schema_fields(schema: object, payload: object) -> list[str]:
    """Check the top-level required list, the supported subset of MCP output schemas."""
    if not isinstance(schema, dict):
        raise SchemaInvalidError("outputSchema must be an object")
    required = schema.get("required", [])
    if not isinstance(required, list) or any(not isinstance(name, str) for name in required):
        raise SchemaInvalidError("outputSchema.required must be an array of strings")
    return [name for name in required if not isinstance(payload, dict) or name not in payload]


def _parse_body(body: object) -> tuple[object, bool]:
    """Return (payload, parse_failed). Structured bodies pass through."""
    if body is None or body == "":
        return None, False
    if isinstance(body, str):
        try:
            # Nested documents use the same safe loader and default bounds as YAML.
            return load_json(body.encode("utf-8"), Limits()), False
        except ParseFailedError:
            return None, True
    if isinstance(body, (dict, list, int, float, bool)):
        return body, False
    return None, True


def _observed_at(value: object) -> str:
    """Preserve a supplied timestamp; reject unusable values, including null."""
    if isinstance(value, str):
        return value
    if isinstance(value, date):
        # Unquoted YAML timestamps load as date/datetime objects. Naive ones
        # stay naive and are refused by max-age freshness (D18).
        return value.isoformat()
    raise SchemaInvalidError("observed_at must be an ISO-8601 string")


def _envelope(
    raw: Mapping[str, JsonValue],
    clock: ReferenceClock,
    *,
    transport_state: TransportState,
    truth_state: TruthState,
    content_source: JsonValue,
    metadata_extra: dict[str, JsonScalar] | None = None,
    default_source_ref: str | None = None,
    default_target_ref: str | None = None,
) -> ObservationEnvelope:
    source_ref = raw.get("source_ref")
    if source_ref is None:
        source_ref = default_source_ref
    if not isinstance(source_ref, str) or not source_ref:
        raise SchemaInvalidError("source_ref must be a non-empty string")
    target_ref = raw.get("target_ref")
    if target_ref is None:
        target_ref = default_target_ref
    if not isinstance(target_ref, str) or not target_ref:
        raise SchemaInvalidError("target_ref must be a non-empty string")
    tool_name = raw.get("tool_name")
    if tool_name is None:
        tool_name = "unspecified-tool"
    if not isinstance(tool_name, str):
        raise SchemaInvalidError("tool_name must be a string")

    digest = content_hash(content_source)
    short = digest.split(":", 1)[1][:12]

    observation_id = raw.get("observation_id")
    tool_call_id = raw.get("tool_call_id")
    observed_at = (
        _observed_at(raw["observed_at"]) if "observed_at" in raw else format_clock(clock.now)
    )
    evidence_raw = raw.get("evidence_refs")
    evidence_refs: tuple[str, ...] = ()
    if evidence_raw is not None:
        if not isinstance(evidence_raw, list) or any(
            not isinstance(e, str) for e in evidence_raw
        ):
            raise SchemaInvalidError("evidence_refs must be an array of strings")
        # Validated above; narrow past JsonValue for tuple().
        evidence_refs = tuple(cast("list[str]", evidence_raw))
    source_version = raw.get("source_version")
    if source_version is not None and not isinstance(source_version, str):
        raise SchemaInvalidError("source_version must be a string or null")

    metadata: dict[str, JsonScalar] = {"input_kind": infer_kind(raw)}
    user_metadata = raw.get("metadata")
    if isinstance(user_metadata, dict):
        for key, value in user_metadata.items():
            if not isinstance(key, str) or isinstance(value, (dict, list)):
                continue  # silently bounded: non-scalars never enter envelopes
            metadata[key] = value
    if metadata_extra:
        metadata.update(metadata_extra)

    return ObservationEnvelope(
        observation_id=(
            observation_id if isinstance(observation_id, str) else f"obs-{short}"
        ),
        tool_call_id=(
            tool_call_id if isinstance(tool_call_id, str) else f"call-{short}"
        ),
        tool_name=tool_name,
        target_ref=target_ref,
        transport_state=transport_state,
        truth_state=truth_state,
        source_ref=source_ref,
        observed_at=observed_at,
        content_hash=digest,
        evidence_refs=evidence_refs,
        reason_codes=(),
        source_version=source_version,
        metadata=metadata,
    )
