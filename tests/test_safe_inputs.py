"""Safe-input tests: limits enforced pre-parse, unsafe YAML rejected, containment."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from resultseal.errors import (
    LimitExceededError,
    ParseFailedError,
    SchemaInvalidError,
    UnsafeInputError,
)
from resultseal.limits import Limits, walk_bounds
from resultseal.safeio import load_json, load_yaml, read_bounded, resolve_under_root

TIGHT = Limits(max_file_bytes=64, max_depth=8, max_nodes=32, max_string_chars=32)


def test_bounded_file_read_keeps_one_overflow_byte(tmp_path: Path) -> None:
    path = tmp_path / "response.json"
    path.write_bytes(b" " * 1024)
    assert len(read_bounded(path, TIGHT)) == TIGHT.max_file_bytes + 1


@pytest.mark.parametrize("loader", [load_json, load_yaml])
def test_duplicate_keys_cannot_replace_an_error_flag(
    loader: Callable[[bytes, Limits], object],
) -> None:
    with pytest.raises(ParseFailedError, match="duplicate key"):
        loader(b'{"result": {"isError": true, "isError": false}}', TIGHT)


def test_unquoted_yaml_boolean_key_is_rejected_as_non_string() -> None:
    with pytest.raises(SchemaInvalidError):
        load_yaml(b"payload: {yes: 1}", TIGHT)


def test_invalid_yaml_unicode_escape_has_a_stable_error() -> None:
    with pytest.raises(ParseFailedError):
        load_yaml(b'a: "\\U00110000"', TIGHT)


def test_oversize_rejected_before_parse() -> None:
    big = b"a" * 65
    with pytest.raises(LimitExceededError):
        load_json(big, TIGHT)
    with pytest.raises(LimitExceededError):
        load_yaml(big, TIGHT)


def test_deep_nesting_rejected() -> None:
    doc = "[" * 9 + "]" * 9
    with pytest.raises(LimitExceededError, match="nesting"):
        load_json(doc.encode(), TIGHT)


def test_json_nesting_beyond_interpreter_stack_is_a_limit_error() -> None:
    # Fits the default size limit but exceeds the C decoder's recursion
    # ceiling, so the parser itself fails before walk_bounds can run.
    doc = "[" * 60_000 + "]" * 60_000
    with pytest.raises(LimitExceededError):
        load_json(doc.encode(), Limits())


@pytest.mark.parametrize(
    "doc",
    ["[" * 30_000 + "]" * 30_000, "".join("  " * i + "-\n" for i in range(64))],
    ids=["flow", "block"],
)
def test_yaml_deep_nesting_rejected_before_composition(doc: str) -> None:
    with pytest.raises(LimitExceededError):
        load_yaml(doc.encode(), Limits())


@pytest.mark.parametrize(
    "doc", [b"a: !!int abc", b"a: !!float xyz", b"a: !!bool maybe", b"a: !!timestamp nope"]
)
def test_yaml_scalar_not_matching_its_tag_is_parse_failed(doc: bytes) -> None:
    with pytest.raises(ParseFailedError):
        load_yaml(doc, Limits())


@pytest.mark.parametrize("offset", ["+02:67", "-02:67", "+2:60"])
def test_yaml_timestamp_cannot_roll_offset_minutes_into_hours(offset: str) -> None:
    timestamp = f"2026-08-21T15:07:00{offset}"
    with pytest.raises(ParseFailedError):
        load_yaml(f"observed_at: {timestamp}".encode(), TIGHT)
    quoted = load_yaml(f'observed_at: "{timestamp}"'.encode(), TIGHT)
    assert quoted == {"observed_at": timestamp}


def test_yaml_timestamp_cannot_discard_fractional_seconds() -> None:
    with pytest.raises(ParseFailedError):
        load_yaml(b"observed_at: 2026-08-21T12:00:00.0000009Z", TIGHT)
    assert load_yaml(b"observed_at: 2026-08-21T12:00:00.123456000Z", TIGHT)


def test_yaml_unhashable_key_rejected_as_unsafe() -> None:
    with pytest.raises(UnsafeInputError):
        load_yaml(b"? [a, b]\n: 1\n", Limits())


def test_long_string_rejected() -> None:
    with pytest.raises(LimitExceededError):
        load_json(('{"s": "' + "x" * 40 + '"}').encode(), TIGHT)


def test_node_count_rejected() -> None:
    with pytest.raises(LimitExceededError, match="nodes"):
        load_json(b"[1,2,3]", Limits(max_nodes=3))


def test_benign_documents_load() -> None:
    assert load_json(b'{"a": [1, 2, {"b": null}]}', TIGHT) == {"a": [1, 2, {"b": None}]}
    assert load_yaml(b"a: 1\nb:\n  - x\n", TIGHT) == {"a": 1, "b": ["x"]}


def test_malformed_json_is_parse_failed() -> None:
    with pytest.raises(ParseFailedError):
        load_json(b"{broken", TIGHT)


def test_json_decoder_integer_limit_has_a_stable_error() -> None:
    import sys

    # Exercise the decoder's documented failure without depending on the host's setting.
    previous = sys.get_int_max_str_digits()
    try:
        sys.set_int_max_str_digits(640)
        with pytest.raises(ParseFailedError):
            load_json(b"9" * 641, Limits())
    finally:
        sys.set_int_max_str_digits(previous)


@pytest.mark.parametrize("data", [b'{"name":"\\ud800"}', b'{"\\udfff":1}'])
def test_json_lone_surrogates_are_rejected(data: bytes) -> None:
    with pytest.raises(SchemaInvalidError):
        load_json(data, Limits())


def test_valid_supplementary_unicode_is_preserved() -> None:
    assert load_json(b'{"name":"\\ud83d\\ude00"}', Limits()) == {"name": "😀"}


def test_malformed_yaml_is_parse_failed() -> None:
    with pytest.raises(ParseFailedError):
        load_yaml(b"a: [unclosed\nb: }{", TIGHT)


def test_yaml_custom_tag_rejected_as_unsafe() -> None:
    payload = b'value: "!!python/object/apply:os.system [\'echo unsafe\']"'
    with pytest.raises(UnsafeInputError):
        load_yaml(payload, TIGHT)


def test_yaml_python_object_tag_rejected_as_unsafe() -> None:
    with pytest.raises(UnsafeInputError):
        load_yaml(b"!!python/object:os.system {}", TIGHT)


def test_yaml_anchor_alias_rejected() -> None:
    with pytest.raises(UnsafeInputError):
        load_yaml(b"a: &x [1]\nb: *x\n", TIGHT)


def test_billion_laughs_style_document_never_expands() -> None:
    bomb = (
        b"a0: &a0 [1,1,1,1,1,1,1,1,1]\n"
        b"a1: &a1 [*a0,*a0,*a0,*a0,*a0,*a0,*a0,*a0,*a0]\n"
    )
    with pytest.raises(UnsafeInputError, match="anchors and aliases"):
        load_yaml(bomb, Limits())


def test_walk_bounds_direct() -> None:
    walk_bounds({"a": [1, 2]}, TIGHT)
    with pytest.raises(LimitExceededError):
        walk_bounds({"a" * 40: 1}, TIGHT)


def test_path_traversal_rejected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    outside = tmp_path / ".." / "escape.json"
    with pytest.raises(UnsafeInputError):
        resolve_under_root(str(outside), tmp_path)
    inside = tmp_path / "sub" / ".." / "ok.json"
    assert resolve_under_root(str(inside), tmp_path) == (tmp_path / "ok.json").resolve()
