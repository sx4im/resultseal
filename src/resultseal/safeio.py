"""Safe loading of untrusted JSON/YAML documents.

YAML is loaded only through the safe loader. Before parsing, the event
stream is scanned: any anchor, alias, or non-YAML-2002 tag is rejected as
``UNSAFE_INPUT`` — this structurally rules out alias-bomb expansion and
object construction. The same scan bounds collection nesting, so deeply
nested input is refused before the recursive composer can exhaust the
interpreter stack. Syntax errors are ``PARSE_FAILED``; size is checked
before parse; depth/nodes/strings immediately after.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import cast

import yaml

from resultseal.errors import (
    LimitExceededError,
    ParseFailedError,
    PathEscapeError,
    SchemaInvalidError,
    UnsafeInputError,
)
from resultseal.limits import Limits, check_size, walk_bounds
from resultseal.models import JsonValue


def read_bounded(path: Path, limits: Limits) -> bytes:
    """Read one byte beyond the ceiling so loaders can detect oversized files."""
    with path.open("rb") as stream:
        return stream.read(max(0, limits.max_file_bytes + 1))


def _json_object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ParseFailedError("duplicate key in JSON object")
    return obj


def load_json(data: bytes, limits: Limits) -> JsonValue:
    check_size(len(data), limits)
    try:
        # json.loads returns Any by contract; walk_bounds validates shape.
        doc = cast(
            JsonValue,
            json.loads(data, parse_constant=_reject_json_constant, object_pairs_hook=_json_object),
        )
    except ValueError as exc:
        # Includes syntax/encoding errors and the decoder's integer-conversion limit.
        raise ParseFailedError("input is not valid JSON", detail=str(exc)[:120]) from exc
    except RecursionError as exc:
        raise LimitExceededError(f"nesting exceeds {limits.max_depth} levels") from exc
    walk_bounds(doc, limits)
    return doc


def _reject_json_constant(value: str) -> None:
    raise ParseFailedError("non-finite constants are not valid JSON", detail=value)


def parse_json_body(
    data: str | bytes, *, limits: Limits | None = None
) -> dict[str, JsonValue] | list[JsonValue]:
    """Parse a bounded JSON object or array for a tool response's body.

    The encoded document has a byte limit. String limits apply to individual
    keys and values after decoding. Pass the result to check or seal for a
    contract decision.
    """
    bounds = limits if limits is not None else Limits()
    if isinstance(data, str):
        # Each character needs at least one byte. Bound the allocation before encoding.
        check_size(len(data), bounds)
        try:
            data = data.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise SchemaInvalidError("JSON body must be valid UTF-8") from exc
    elif not isinstance(data, bytes):
        raise SchemaInvalidError("JSON body must be text or bytes")
    document = load_json(data, bounds)
    # A decoded string in body would be interpreted as a second JSON document.
    if not isinstance(document, (dict, list)):
        raise SchemaInvalidError("JSON body must contain an object or array")
    return document


class _UniqueKeyLoader(yaml.SafeLoader):  # type: ignore[misc]
    """Reject ambiguous keys and invalid offsets before PyYAML normalizes them."""

    def construct_scalar(self, node: yaml.ScalarNode) -> str:
        value: str = super().construct_scalar(node)
        # YAML permits single-digit offset hours. PyYAML carries excess minutes
        # into the hours, so the original offset must be checked on the scalar.
        if node.tag == "tag:yaml.org,2002:timestamp":
            if re.search(r"[+-]\d{1,2}:[6-9]\d$", value):
                raise ParseFailedError("invalid YAML timestamp offset")
            if re.search(r"\.\d{6}0*[1-9]", value):
                raise ParseFailedError("YAML timestamp exceeds microsecond precision")
        return value

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[object, object]:
        mapping: dict[object, object] = super().construct_mapping(node, deep=deep)
        if len(mapping) != len(node.value):
            raise ParseFailedError("duplicate key in YAML mapping")
        return mapping


def load_yaml(data: bytes, limits: Limits) -> JsonValue:
    check_size(len(data), limits)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ParseFailedError("input is not valid UTF-8", detail=str(exc)[:120]) from exc
    _scan_events(text, limits)
    try:
        doc: object = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.constructor.ConstructorError as exc:
        raise UnsafeInputError(
            "YAML document uses an unsupported construct",
            detail=str(exc.problem)[:120],
        ) from exc
    except yaml.YAMLError as exc:
        raise ParseFailedError("input is not valid YAML", detail=str(exc)[:120]) from exc
    except (ValueError, LookupError, AttributeError, OverflowError) as exc:
        # PyYAML's safe constructor raises bare builtins for explicitly tagged
        # scalars that do not parse under their tag (``!!int abc``,
        # ``!!bool maybe``, ``!!timestamp nope``).
        raise ParseFailedError(
            "YAML scalar does not match its tag", detail=str(exc)[:120]
        ) from exc
    if doc is not None and not isinstance(doc, (str, int, float, bool, dict, list)):
        raise LimitExceededError("document root must be a mapping, sequence, or scalar")
    walk_bounds(doc, limits)
    return doc


def resolve_under_root(path_text: str, root: Path) -> Path:
    """Resolve *path_text* and require it to stay inside *root*."""
    root_resolved = root.resolve()
    candidate = Path(path_text)
    resolved = candidate.resolve() if candidate.is_absolute() else (
        root_resolved / candidate
    ).resolve()
    if resolved != root_resolved and root_resolved not in resolved.parents:
        raise PathEscapeError(
            "path escapes its allowed root",
            detail=f"{path_text!r} resolves outside {str(root_resolved)!r}",
        )
    return resolved


# Only these yaml.org,2002 tags may appear. Everything else — including the
# `!!` shorthand of anything outside this set, e.g. python/object — is unsafe.
_ALLOWED_YAML_TAGS = frozenset(
    {
        "tag:yaml.org,2002:str",
        "tag:yaml.org,2002:int",
        "tag:yaml.org,2002:float",
        "tag:yaml.org,2002:bool",
        "tag:yaml.org,2002:null",
        "tag:yaml.org,2002:seq",
        "tag:yaml.org,2002:map",
        "tag:yaml.org,2002:timestamp",
    }
)


def _scan_events(text: str, limits: Limits) -> None:
    # Events are consumed lazily: PyYAML's scanner is quadratic in flow
    # nesting depth, so the depth bound must trip before the whole document
    # is tokenized.
    depth = 0
    try:
        for event in yaml.parse(text):
            if isinstance(event, yaml.CollectionStartEvent):
                depth += 1
                if depth > limits.max_depth:
                    raise LimitExceededError(f"nesting exceeds {limits.max_depth} levels")
            elif isinstance(event, yaml.CollectionEndEvent):
                depth -= 1
            anchor = getattr(event, "anchor", None)
            if anchor:
                raise UnsafeInputError(
                    "YAML anchors and aliases are not accepted", detail=str(anchor)[:80]
                )
            tag = getattr(event, "tag", None)
            if tag is None:
                continue
            tag_text = str(tag)
            if tag_text in _ALLOWED_YAML_TAGS:
                continue
            raise UnsafeInputError("custom YAML tags are not accepted", detail=tag_text[:80])
    except (yaml.YAMLError, ValueError, OverflowError) as exc:
        raise ParseFailedError("input is not valid YAML", detail=str(exc)[:120]) from exc
