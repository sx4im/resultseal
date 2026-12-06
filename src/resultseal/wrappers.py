"""Thin, zero-dependency drop-in wrappers for MCP tool results and agent tools.

These helpers graduate the repeated guard boilerplate from framework tool
definitions and MCP client handlers without importing any agent framework or
MCP SDK. Framework decorators (LangChain ``@tool``, Pydantic-AI
``@agent.tool_plain``, smolagents ``@tool``, CrewAI ``@tool``, LlamaIndex
``FunctionTool``, AutoGen) introspect ``__name__``, ``__doc__``,
``__annotations__``, and ``inspect.signature`` transparently through
:func:`seal_tool`.
"""

from __future__ import annotations

import functools
import inspect
import json
from collections.abc import Callable, Coroutine, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, ParamSpec, Protocol, TypeAlias, cast, overload

from resultseal.api import BlockedObservation, CheckResult, check, load_contract
from resultseal.errors import InvalidArgumentError, SchemaInvalidError
from resultseal.limits import Limits
from resultseal.models import Contract

ContractSource: TypeAlias = Contract | str | Path | Mapping[str, object]
WrapperKind: TypeAlias = Literal["json", "mcp", "http_json", "stdio"]
NowProvider: TypeAlias = datetime | Callable[[], datetime]

_WRAPPER_KINDS = frozenset({"json", "mcp", "http_json", "stdio"})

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
) -> dict[str, object]:
    """Translate an MCP tool result into a ResultSeal adapter input mapping.

    Accepts MCP dicts (``structuredContent``, ``isError``, ``outputSchema``,
    ``content``, ``text``), MCP SDK-like objects (duck-typed via ``getattr``
    for camelCase and snake_case attributes), content-block sequences
    (``[{"type": "text", "text": "..."}]`` or objects with ``.type`` /
    ``.text``), and JSON or plain text strings.

    Text blocks containing a JSON object or array are parsed safely (rejecting
    non-finite constants) and emitted as ``kind: "json"`` so large JSON
    payloads are bounded per string, depth, and node count rather than as a
    single 16 KiB string. When ``isError`` is true or ``structuredContent`` is
    present, emits ``kind: "mcp"`` and preserves ``outputSchema`` if supplied.
    """
    identity: dict[str, object] = {
        "source_ref": source_ref,
        "target_ref": target_ref,
        "tool_name": tool_name,
    }
    if tool_call_id is not None:
        identity["tool_call_id"] = tool_call_id

    structured, is_error, output_schema, text = _extract_mcp_fields(result)

    if is_error or structured is not None:
        mcp: dict[str, object] = {"kind": "mcp", **identity, "isError": is_error}
        if structured is not None:
            mcp["structuredContent"] = structured
        if output_schema is not None:
            mcp["outputSchema"] = output_schema
        if text:
            mcp["text"] = text
        return mcp

    document = _json_document(text)
    if document is not None:
        return {"kind": "json", **identity, "body": document}

    fallback: dict[str, object] = {
        "kind": "mcp",
        **identity,
        "isError": False,
        "text": text,
    }
    if output_schema is not None:
        fallback["outputSchema"] = output_schema
    return fallback


def check_mcp_result(
    result: object,
    contract: ContractSource,
    *,
    source_ref: str | None = None,
    target_ref: str | None = None,
    tool_name: str = "unspecified-tool",
    tool_call_id: str | None = None,
    now: datetime | None = None,
    limits: Limits | None = None,
) -> CheckResult:
    """Normalize an MCP tool result and evaluate it against *contract*."""
    resolved = _resolve_contract(contract, limits)
    raw = mcp_adapter_input(
        result,
        source_ref=resolved.source_ref if source_ref is None else source_ref,
        target_ref=resolved.target_ref if target_ref is None else target_ref,
        tool_name=tool_name,
        tool_call_id=tool_call_id,
    )
    return check(raw, resolved, now=now, limits=limits)


def seal_mcp_result(
    result: object,
    contract: ContractSource,
    *,
    source_ref: str | None = None,
    target_ref: str | None = None,
    tool_name: str = "unspecified-tool",
    tool_call_id: str | None = None,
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
    raw.setdefault("kind", kind)
    raw.setdefault("source_ref", source_ref)
    # Preserve HTTP response_target / request_target so a fallback target_ref
    # never masks an explicit target identity returned by the tool.
    if kind != "http_json" or (
        "response_target" not in raw and "request_target" not in raw
    ):
        raw.setdefault("target_ref", target_ref)
    raw.setdefault("tool_name", tool_name)
    return raw


def _extract_mcp_fields(result: object) -> tuple[object, bool, object, str]:
    if isinstance(result, str):
        return None, False, None, result
    if isinstance(result, (list, tuple)):
        return None, False, None, _extract_text(result)
    read: Callable[[str], object] = (
        result.get
        if isinstance(result, Mapping)
        else lambda name: getattr(result, name, None)
    )
    structured = _first_non_none(read, "structuredContent", "structured_content")
    is_error = read("isError") is True or read("is_error") is True
    output_schema = _first_non_none(read, "outputSchema", "output_schema")
    text = _extract_text(read("content"))
    if not text:
        raw_text = read("text")
        if isinstance(raw_text, str):
            text = raw_text
    return structured, is_error, output_schema, text


def _first_non_none(read: Callable[[str], object], primary: str, fallback: str) -> object:
    value = read(primary)
    return value if value is not None else read(fallback)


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


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite constant {value}")


def _json_document(text: str) -> object:
    if not text.lstrip().startswith(("{", "[")):
        return None
    try:
        document: object = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return None
    return document if isinstance(document, (dict, list)) else None
