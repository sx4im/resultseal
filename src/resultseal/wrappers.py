"""Guard MCP results and agent tools without importing a framework or MCP SDK."""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable, Coroutine, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, ParamSpec, Protocol, TypeAlias, cast, overload

from resultseal.api import BlockedObservation, CheckResult, check, load_contract
from resultseal.errors import InvalidArgumentError, SchemaInvalidError
from resultseal.limits import Limits
from resultseal.models import Contract
from resultseal.normalize import http_target, mcp_fields, parse_mcp_text

ContractSource: TypeAlias = Contract | str | Path | Mapping[str, object]
WrapperKind: TypeAlias = Literal["json", "mcp", "http_json", "stdio"]
NowProvider: TypeAlias = datetime | Callable[[], datetime]

_WRAPPER_KINDS = frozenset({"json", "mcp", "http_json", "stdio"})
_MISSING = object()

_P = ParamSpec("_P")


class _ToolDecorator(Protocol):
    @overload
    def __call__(
        self, fn: Callable[_P, Coroutine[Any, Any, Any]]
    ) -> Callable[_P, Coroutine[Any, Any, object]]: ...

    @overload
    def __call__(self, fn: Callable[_P, Any]) -> Callable[_P, object]: ...


def mcp_adapter_input(
    result: object,
    *,
    source_ref: str,
    target_ref: str,
    tool_name: str = "unspecified-tool",
    tool_call_id: str | None = None,
    evidence_refs: list[str] | None = None,
) -> dict[str, object]:
    """Translate an MCP tool result into a ResultSeal adapter input mapping.

    Accepts MCP dicts (``structuredContent``, ``isError``, ``outputSchema``,
    ``content``, ``text``), MCP SDK-like objects (duck-typed via ``getattr``
    for camelCase and snake_case attributes), content-block sequences
    (``[{"type": "text", "text": "..."}]`` or objects with ``.type`` /
    ``.text``), and JSON or plain text strings.

    Only the caller can supply verified evidence references. A tool result
    can carry its own source, target, timestamp and version.
    The supplied references fill in missing values. Flat text takes precedence
    over content blocks. Text starting with ``{`` or ``[`` must be valid bounded
    JSON. If an output schema is present the parsed document becomes structured
    content so the MCP adapter still checks its required fields.
    """
    identity: dict[str, object] = {
        "source_ref": source_ref,
        "target_ref": target_ref,
        "tool_name": tool_name,
    }
    if tool_call_id is not None:
        identity["tool_call_id"] = tool_call_id
    if evidence_refs is not None:
        identity["evidence_refs"] = evidence_refs
    if isinstance(result, Mapping):
        for key in ("source_ref", "target_ref", "observed_at", "source_version"):
            if key in result:
                identity[key] = result[key]

    structured, is_error, output_schema, text = _extract_mcp_fields(result)
    if not is_error and structured is None:
        document = parse_mcp_text(text)
        if isinstance(document, (dict, list)):
            if output_schema is _MISSING:
                return {"kind": "json", **identity, "body": document}
            structured = document
            text = ""

    mcp: dict[str, object] = {"kind": "mcp", **identity, "isError": is_error}
    if structured is not None:
        mcp["structuredContent"] = structured
    if output_schema is not _MISSING:
        mcp["outputSchema"] = output_schema
    if text or structured is None:
        mcp["text"] = text
    return mcp


def check_mcp_result(
    result: object,
    contract: ContractSource,
    *,
    source_ref: str | None = None,
    target_ref: str | None = None,
    tool_name: str = "unspecified-tool",
    tool_call_id: str | None = None,
    evidence_refs: list[str] | None = None,
    now: datetime | None = None,
    limits: Limits | None = None,
) -> CheckResult:
    """Check an MCP result with any evidence the caller independently verified."""
    resolved = _resolve_contract(contract, limits)
    raw = mcp_adapter_input(
        result,
        source_ref=resolved.source_ref if source_ref is None else source_ref,
        target_ref=resolved.target_ref if target_ref is None else target_ref,
        tool_name=tool_name,
        tool_call_id=tool_call_id,
        evidence_refs=evidence_refs,
    )
    _check_explicit_refs(raw, source_ref, target_ref)
    return check(raw, resolved, now=now, limits=limits)


def seal_mcp_result(
    result: object,
    contract: ContractSource,
    *,
    source_ref: str | None = None,
    target_ref: str | None = None,
    tool_name: str = "unspecified-tool",
    tool_call_id: str | None = None,
    evidence_refs: list[str] | None = None,
    now: datetime | None = None,
    limits: Limits | None = None,
) -> object:
    """Return the verified payload of an MCP result, or raise :class:`BlockedObservation`."""
    checked = check_mcp_result(
        result,
        contract,
        source_ref=source_ref,
        target_ref=target_ref,
        tool_name=tool_name,
        tool_call_id=tool_call_id,
        evidence_refs=evidence_refs,
        now=now,
        limits=limits,
    )
    if not checked.sealed:
        raise BlockedObservation(checked)
    return checked.payload


def seal_tool(
    contract: ContractSource,
    *,
    source_ref: str | None = None,
    target_ref: str | None = None,
    tool_name: str | None = None,
    kind: WrapperKind = "json",
    now: NowProvider | None = None,
    limits: Limits | None = None,
    on_result: Callable[[CheckResult], object] | None = None,
) -> _ToolDecorator:
    """Decorate a sync or async tool function so its return value is sealed.

    *contract* is loaded once when the decorator is constructed, and *kind* is
    validated eagerly. The wrapped function preserves ``__name__``, ``__doc__``,
    ``__annotations__``, and ``inspect.signature``. When *on_result* is given,
    it receives every :class:`CheckResult` (sealed or blocked) before
    :class:`BlockedObservation` is raised on a blocked result.
    """
    if not isinstance(kind, str) or kind not in _WRAPPER_KINDS:
        raise InvalidArgumentError(
            f"unsupported kind {kind!r}; expected one of 'json', 'mcp', 'http_json', 'stdio'"
        )
    resolved_contract = _resolve_contract(contract, limits)
    resolved_source = resolved_contract.source_ref if source_ref is None else source_ref
    resolved_target = resolved_contract.target_ref if target_ref is None else target_ref

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        effective_tool_name = (
            getattr(fn, "__name__", "unspecified-tool") if tool_name is None else tool_name
        )

        def evaluate_output(output: object) -> object:
            raw = _build_adapter_input(
                output,
                kind=kind,
                source_ref=resolved_source,
                target_ref=resolved_target,
                tool_name=effective_tool_name,
            )
            _check_explicit_refs(raw, source_ref, target_ref)
            checked = check(raw, resolved_contract, now=_resolve_now(now), limits=limits)
            if on_result is not None:
                on_result(checked)
            if not checked.sealed:
                raise BlockedObservation(checked)
            return checked.payload

        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> object:
                output = await fn(*args, **kwargs)
                return evaluate_output(output)

            return async_wrapper

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> object:
            output = fn(*args, **kwargs)
            return evaluate_output(output)

        return sync_wrapper

    return cast("_ToolDecorator", decorate)


def _resolve_contract(contract: ContractSource, limits: Limits | None) -> Contract:
    if isinstance(contract, Contract):
        return contract
    return load_contract(contract, limits=limits)


def _resolve_now(now: NowProvider | None) -> datetime | None:
    if callable(now):
        return now()
    return now


def _check_explicit_refs(
    raw: Mapping[str, object], source_ref: str | None, target_ref: str | None
) -> None:
    for key, supplied in (("source_ref", source_ref), ("target_ref", target_ref)):
        if supplied is not None and raw[key] != supplied:
            raise SchemaInvalidError(f"tool result conflicts with explicit {key}")


def _build_adapter_input(
    output: object,
    *,
    kind: WrapperKind,
    source_ref: str,
    target_ref: str,
    tool_name: str,
) -> dict[str, object]:
    if kind == "json":
        return {
            "kind": "json",
            "source_ref": source_ref,
            "target_ref": target_ref,
            "tool_name": tool_name,
            "body": output,
        }
    if kind == "mcp":
        return mcp_adapter_input(
            output,
            source_ref=source_ref,
            target_ref=target_ref,
            tool_name=tool_name,
        )
    if not isinstance(output, Mapping):
        raise SchemaInvalidError(f"{kind} tool must return a mapping")
    if any(not isinstance(key, str) for key in output):
        raise SchemaInvalidError(f"{kind} tool mapping keys must be strings")
    raw: dict[str, object] = dict(output)
    if raw.setdefault("kind", kind) != kind:
        raise SchemaInvalidError(f"{kind} tool returned a conflicting kind")
    raw.setdefault("source_ref", source_ref)
    # Resolve the observed HTTP identity before applying or checking a caller's label.
    if kind == "http_json" and ("response_target" in raw or "request_target" in raw):
        raw["target_ref"] = http_target(raw)
    raw.setdefault("target_ref", target_ref)
    raw.setdefault("tool_name", tool_name)
    return raw


def _extract_mcp_fields(result: object) -> tuple[object, bool, object, str]:
    if isinstance(result, str):
        return None, False, _MISSING, result
    if isinstance(result, (list, tuple)):
        return None, False, _MISSING, _extract_text(result)

    if isinstance(result, Mapping):
        fields = result
    else:
        # SDKs use None for optional attributes. Explicit JSON nulls in
        # mappings must survive until the corresponding field is validated.
        names = (
            "structuredContent", "structured_content", "isError", "is_error",
            "outputSchema", "output_schema", "text", "content",
        )
        fields = {key: value for key in names if (value := getattr(result, key, None)) is not None}

    structured, is_error, schema = mcp_fields(fields, default_schema=_MISSING)
    text = fields.get("text")
    if not isinstance(text, str):
        text = _extract_text(fields.get("content"))
    return structured, is_error, schema, text


def _extract_text(blocks: object) -> str:
    if isinstance(blocks, str):
        return blocks
    if not isinstance(blocks, (list, tuple)):
        return ""
    parts: list[str] = []
    for block in blocks:
        if isinstance(block, Mapping):
            kind, text = block.get("type"), block.get("text")
        else:
            kind, text = getattr(block, "type", None), getattr(block, "text", None)
        if kind == "text" and isinstance(text, str):
            parts.append(text)
    return "\n".join(parts)
