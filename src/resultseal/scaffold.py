"""Contract scaffolding: pure-data starter templates, sample inference, and path-safe writing.

Generated contracts are always validated through ``Contract.from_dict`` before
being rendered to canonical pretty JSON. Sample inference is fail-closed:
errored MCP results, non-2xx/3xx HTTP responses, non-zero stdio exit codes,
malformed structured bodies, and empty payloads are all refused.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from resultseal.errors import (
    InvalidArgumentError,
    ParseFailedError,
    PathEscapeError,
    SchemaInvalidError,
)
from resultseal.limits import Limits
from resultseal.models import SCHEMA_VERSION, Contract, JsonValue
from resultseal.safeio import load_json, load_yaml, resolve_under_root

CONTRACT_SCHEMA_URL = "https://resultseal.dev/schemas/contract.v1.json"

_ADAPTER_KINDS = frozenset({"mcp", "http_json", "json", "stdio", "yaml", "claim_only"})
_EFFECT_CLAIM_TYPES = frozenset({"effect_observed", "task_complete"})
_ENVELOPE_KEYS = frozenset(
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
_MCP_MARKER_KEYS = ("structuredContent", "isError", "outputSchema")
_MCP_ALL_KEYS = _ENVELOPE_KEYS | {
    "content",
    "structuredContent",
    "isError",
    "outputSchema",
    "text",
    "_meta",
}
_STDIO_MARKER_KEYS = ("exit_code", "stdout", "stderr")
_STDIO_ALL_KEYS = _ENVELOPE_KEYS | {"exit_code", "stdout", "stderr", "command", "output_format"}
_HTTP_ALL_KEYS = _ENVELOPE_KEYS | {
    "status_code",
    "body",
    "headers",
    "request_target",
    "response_target",
}
_JSON_ADAPTER_KEYS = _ENVELOPE_KEYS | {"body"}
_JSON_IDENTITY_KEYS = (
    "source_ref",
    "target_ref",
    "tool_name",
    "observation_id",
    "tool_call_id",
    "observed_at",
)
_DEFAULT_TOOL_FALLBACK = "unspecified-tool"


@dataclass(frozen=True)
class ContractTemplate:
    """Declarative starter contract specification."""

    name: str
    default_tool: str
    claim_type: str
    required_fields: tuple[str, ...]
    source_ref: str
    target_ref: str
    not_found_sentinel: str | None = None


@dataclass(frozen=True)
class _ExtractedSample:
    payload: object
    tool_name: str | None = None
    source_ref: str | None = None
    target_ref: str | None = None


_TEMPLATES: dict[str, ContractTemplate] = {
    spec.name: spec
    for spec in (
        ContractTemplate(
            name="github-issue",
            default_tool="mcp__github__get_issue",
            claim_type="found",
            required_fields=("number", "title", "state"),
            source_ref="mcp://github",
            target_ref="github:issue",
        ),
        ContractTemplate(
            name="github-pr",
            default_tool="mcp__github__get_pull_request",
            claim_type="found",
            required_fields=("number", "title", "state", "head"),
            source_ref="mcp://github",
            target_ref="github:pull_request",
        ),
        ContractTemplate(
            name="postgres-query",
            default_tool="mcp__postgres__query",
            claim_type="read_complete",
            required_fields=("rows",),
            source_ref="mcp://postgres",
            target_ref="postgres:query",
        ),
        ContractTemplate(
            name="http-json",
            default_tool="mcp__http__request",
            claim_type="found",
            required_fields=("id",),
            source_ref="http://api.example.invalid",
            target_ref="http:resource",
        ),
        ContractTemplate(
            name="not-found",
            default_tool="mcp__crm__find_record",
            claim_type="not_found",
            required_fields=(),
            source_ref="mcp://service",
            target_ref="service:record",
            not_found_sentinel="NOT_FOUND",
        ),
    )
}


def list_templates() -> tuple[str, ...]:
    """Return sorted built-in starter template names."""
    return tuple(sorted(_TEMPLATES))


def get_template(name: str) -> ContractTemplate:
    """Look up a built-in starter template by name."""
    spec = _TEMPLATES.get(name)
    if spec is None:
        available = ", ".join(list_templates())
        raise InvalidArgumentError(
            "unknown contract template", detail=f"{name!r}; available: {available}"
        )
    return spec


def render_template(
    name: str,
    *,
    tool_name: str | None = None,
    claim_type: str | None = None,
    source_ref: str | None = None,
    target_ref: str | None = None,
    not_found_sentinel: str | None = None,
) -> str:
    """Render a validated built-in starter template as canonical pretty JSON."""
    spec = get_template(name)
    if tool_name is not None:
        validate_tool_name(tool_name)
    if tool_name is not None and tool_name != spec.default_tool:
        derived_source, derived_target = _derive_refs(tool_name)
        resolved_source = source_ref if source_ref is not None else derived_source
        resolved_target = target_ref if target_ref is not None else derived_target
    else:
        resolved_source = source_ref if source_ref is not None else spec.source_ref
        resolved_target = target_ref if target_ref is not None else spec.target_ref
    return _render_contract_doc(
        claim_type=claim_type if claim_type is not None else spec.claim_type,
        required_fields=list(spec.required_fields),
        source_ref=resolved_source,
        target_ref=resolved_target,
        not_found_sentinel=(
            not_found_sentinel if not_found_sentinel is not None else spec.not_found_sentinel
        ),
    )


def infer_tool_name(samples: Sequence[object]) -> str | None:
    """Return the single consistent tool_name across *samples*, or None."""
    extracted = [_extract_sample(sample) for sample in samples]
    return _consistent_value([item.tool_name for item in extracted])


def infer_contract(
    samples: Sequence[object],
    *,
    tool_name: str | None = None,
    claim_type: str = "found",
    source_ref: str | None = None,
    target_ref: str | None = None,
    not_found_sentinel: str | None = None,
) -> str:
    """Infer and validate a starter contract from one or more sample responses."""
    if not samples:
        raise InvalidArgumentError("at least one sample is required")
    if tool_name is not None:
        validate_tool_name(tool_name)

    extracted = [_extract_sample(sample) for sample in samples]
    payloads = [item.payload for item in extracted]

    dict_payloads = [payload for payload in payloads if isinstance(payload, dict)]
    if len(dict_payloads) == len(payloads):
        key_sets = [_valid_top_level_keys(payload) for payload in dict_payloads]
        required_fields = sorted(set.intersection(*key_sets))[:64]
    else:
        required_fields = []

    inferred_tool = tool_name if tool_name is not None else _consistent_value(
        [item.tool_name for item in extracted]
    )
    sample_source = _consistent_value([item.source_ref for item in extracted])
    sample_target = _consistent_value([item.target_ref for item in extracted])
    derived_source, derived_target = _derive_refs(inferred_tool or _DEFAULT_TOOL_FALLBACK)

    resolved_source = (
        source_ref
        if source_ref is not None
        else (sample_source if sample_source is not None else derived_source)
    )
    resolved_target = (
        target_ref
        if target_ref is not None
        else (sample_target if sample_target is not None else derived_target)
    )

    return _render_contract_doc(
        claim_type=claim_type,
        required_fields=required_fields,
        source_ref=resolved_source,
        target_ref=resolved_target,
        not_found_sentinel=not_found_sentinel,
    )


def validate_tool_name(name: str) -> str:
    """Ensure *name* is safe to use as a single contract filename stem."""
    if not isinstance(name, str) or not name or not name.strip():
        raise PathEscapeError("tool name must be a non-empty string")
    if "\x00" in name:
        raise PathEscapeError("tool name must not contain NUL bytes")
    if "/" in name or "\\" in name:
        raise PathEscapeError("tool name must not contain path separators", detail=name[:80])
    if ".." in name:
        raise PathEscapeError("tool name must not contain '..'", detail=name[:80])
    if name.startswith("."):
        raise PathEscapeError("tool name must not start with '.'", detail=name[:80])
    return name


def default_contract_path(tool_name: str, root: Path = Path(".")) -> Path:
    """Resolve ``<root>/.resultseal/contracts/<tool_name>.json`` safely."""
    safe_name = validate_tool_name(tool_name)
    contracts_root = resolve_under_root(".resultseal/contracts", root)
    return resolve_under_root(f"{safe_name}.json", contracts_root)


def write_contract_file(path: Path, text: str, *, force: bool = False) -> Path:
    """Write contract *text* to *path*, refusing to overwrite unless *force* is True."""
    if (path.exists() or path.is_symlink()) and not force:
        raise InvalidArgumentError(
            "contract file already exists; pass --force to overwrite", detail=str(path)
        )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise ParseFailedError("contract file could not be written", detail=str(exc)[:120]) from exc
    return path


def _render_contract_doc(
    *,
    claim_type: str,
    required_fields: list[str],
    source_ref: str,
    target_ref: str,
    not_found_sentinel: str | None,
) -> str:
    doc: dict[str, JsonValue] = {
        "$schema": CONTRACT_SCHEMA_URL,
        "schema_version": SCHEMA_VERSION,
        "claim_type": claim_type,
        "required_fields": list(required_fields),
        "freshness": {"mode": "not_required"},
        "source_ref": source_ref,
        "target_ref": target_ref,
    }
    if not_found_sentinel is not None:
        doc["not_found_sentinel"] = not_found_sentinel
    if claim_type in _EFFECT_CLAIM_TYPES:
        doc["effect_evidence_required"] = True
    Contract.from_dict(doc)
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def _derive_refs(tool_name: str) -> tuple[str, str]:
    if tool_name.startswith("mcp__"):
        parts = tool_name.split("__", 2)
        if len(parts) == 3 and parts[1] and parts[2]:
            server, action = parts[1], parts[2]
            return f"mcp://{server}", f"{server}:{action}"
    return tool_name, tool_name


def _consistent_value(values: Sequence[str | None]) -> str | None:
    present = {v for v in values if isinstance(v, str) and v}
    if len(present) == 1:
        return next(iter(present))
    return None


def _valid_top_level_keys(payload: Mapping[object, object]) -> set[str]:
    return {key for key in payload if isinstance(key, str) and 1 <= len(key) <= 256}


def _is_empty_payload(payload: object) -> bool:
    return payload is None or payload == "" or payload == {} or payload == []


def _non_empty_str(raw: Mapping[object, object], key: str) -> str | None:
    value = raw.get(key)
    return value if isinstance(value, str) and value else None


def _envelope_sample(
    raw: Mapping[object, object], payload: object, *, target_ref: str | None = None
) -> _ExtractedSample:
    return _ExtractedSample(
        payload=payload,
        tool_name=_non_empty_str(raw, "tool_name"),
        source_ref=_non_empty_str(raw, "source_ref"),
        target_ref=target_ref if target_ref is not None else _non_empty_str(raw, "target_ref"),
    )


def _extract_sample(sample: object) -> _ExtractedSample:
    if not isinstance(sample, dict):
        if _is_empty_payload(sample):
            raise SchemaInvalidError("empty sample payload cannot be used to infer a contract")
        return _ExtractedSample(payload=sample)

    if not sample:
        raise SchemaInvalidError("empty sample payload cannot be used to infer a contract")

    raw_kind = sample.get("kind")
    explicit_kind = raw_kind if isinstance(raw_kind, str) and raw_kind in _ADAPTER_KINDS else None

    if explicit_kind == "claim_only":
        raise SchemaInvalidError("claim_only samples carry no tool evidence")
    if explicit_kind == "mcp" or (explicit_kind is None and _looks_like_mcp(sample)):
        return _extract_mcp(sample)
    if explicit_kind == "stdio" or (explicit_kind is None and _looks_like_stdio(sample)):
        return _extract_stdio(sample)
    if explicit_kind == "http_json" or (explicit_kind is None and _looks_like_http(sample)):
        return _extract_http(sample)
    if explicit_kind == "json" or (explicit_kind is None and _looks_like_json_adapter(sample)):
        return _extract_json_adapter(sample)
    if explicit_kind == "yaml":
        return _extract_yaml_adapter(sample)
    return _ExtractedSample(payload=sample)


def _looks_like_mcp(sample: Mapping[object, object]) -> bool:
    if any(key in sample for key in _MCP_MARKER_KEYS):
        return True
    return (
        "content" in sample
        and isinstance(sample["content"], list)
        and set(sample) <= _MCP_ALL_KEYS
    )


def _looks_like_stdio(sample: Mapping[object, object]) -> bool:
    return any(key in sample for key in _STDIO_MARKER_KEYS) and set(sample) <= _STDIO_ALL_KEYS


def _looks_like_http(sample: Mapping[object, object]) -> bool:
    return "status_code" in sample and set(sample) <= _HTTP_ALL_KEYS


def _looks_like_json_adapter(sample: Mapping[object, object]) -> bool:
    return (
        "body" in sample
        and set(sample) <= _JSON_ADAPTER_KEYS
        and any(key in sample for key in _JSON_IDENTITY_KEYS)
    )


def _extract_mcp(raw: Mapping[object, object]) -> _ExtractedSample:
    is_error = raw.get("isError")
    if is_error is True:
        raise SchemaInvalidError(
            "errored MCP sample cannot be used to infer a contract", detail="isError is true"
        )
    if is_error is not None and not isinstance(is_error, bool):
        raise SchemaInvalidError("MCP isError field must be a boolean")

    payload: object
    if raw.get("structuredContent") is not None:
        payload = raw["structuredContent"]
    elif "content" in raw:
        content = raw["content"]
        if not isinstance(content, list):
            raise SchemaInvalidError("MCP content must be an array")
        text_parts = [
            block["text"]
            for block in content
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        ]
        payload = _parse_optional_json_text("\n".join(text_parts)) if text_parts else None
    elif isinstance(text := raw.get("text"), str):
        payload = _parse_optional_json_text(text)
    else:
        payload = None

    if _is_empty_payload(payload):
        raise SchemaInvalidError("empty MCP sample payload cannot be used to infer a contract")
    return _envelope_sample(raw, payload)


def _extract_http(raw: Mapping[object, object]) -> _ExtractedSample:
    status = raw.get("status_code")
    if isinstance(status, bool) or not isinstance(status, int):
        raise SchemaInvalidError("status_code must be an integer")
    if not 200 <= status < 400:
        raise SchemaInvalidError(
            "HTTP sample status_code must be in 200..399", detail=str(status)
        )
    payload = _parse_strict_body(raw.get("body"), label="HTTP sample body")
    if _is_empty_payload(payload):
        raise SchemaInvalidError("empty HTTP sample body cannot be used to infer a contract")
    target = (
        _non_empty_str(raw, "target_ref")
        or _non_empty_str(raw, "response_target")
        or _non_empty_str(raw, "request_target")
    )
    return _envelope_sample(raw, payload, target_ref=target)


def _extract_json_adapter(raw: Mapping[object, object]) -> _ExtractedSample:
    payload = _parse_strict_body(raw.get("body"), label="JSON sample body")
    if _is_empty_payload(payload):
        raise SchemaInvalidError("empty JSON sample body cannot be used to infer a contract")
    return _envelope_sample(raw, payload)


def _extract_stdio(raw: Mapping[object, object]) -> _ExtractedSample:
    exit_code = raw.get("exit_code")
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise SchemaInvalidError("exit_code must be an integer")
    if exit_code != 0:
        raise SchemaInvalidError(
            "non-zero stdio exit_code cannot be used to infer a contract",
            detail=str(exit_code),
        )
    stdout = raw.get("stdout")
    output_format = raw.get("output_format")
    payload: object
    if isinstance(stdout, str):
        if output_format == "json":
            payload = _parse_strict_body(stdout, label="stdio JSON stdout")
        else:
            payload = _parse_optional_json_text(stdout)
    elif isinstance(stdout, (dict, list, int, float, bool)):
        payload = stdout
    else:
        payload = None
    if _is_empty_payload(payload):
        raise SchemaInvalidError("empty stdio stdout cannot be used to infer a contract")
    return _envelope_sample(raw, payload)


def _extract_yaml_adapter(raw: Mapping[object, object]) -> _ExtractedSample:
    value = raw.get("value")
    if not isinstance(value, str):
        raise SchemaInvalidError("yaml inputs require a string 'value'")
    payload = load_yaml(value.encode("utf-8"), Limits())
    if _is_empty_payload(payload):
        raise SchemaInvalidError("empty YAML sample payload cannot be used to infer a contract")
    return _envelope_sample(raw, payload)


def _parse_optional_json_text(text: str) -> object:
    if not text:
        return ""
    try:
        return load_json(text.encode("utf-8"), Limits())
    except ParseFailedError:
        return text


def _parse_strict_body(body: object, *, label: str) -> object:
    if body is None or body == "":
        return None
    if isinstance(body, str):
        try:
            return load_json(body.encode("utf-8"), Limits())
        except ParseFailedError as exc:
            raise SchemaInvalidError(f"{label} is not valid JSON", detail=exc.detail) from exc
    if isinstance(body, (dict, list, int, float, bool)):
        return body
    raise SchemaInvalidError(f"{label} must be JSON-shaped")
