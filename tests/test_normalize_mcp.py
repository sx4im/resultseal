"""MCP-style adapter tests: structuredContent, outputSchema, isError conflicts."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

import resultseal
from resultseal.errors import LimitExceededError, ParseFailedError, SchemaInvalidError
from resultseal.models import JsonValue, TransportState, TruthState
from resultseal.normalize import infer_kind, normalize
from resultseal.rules import ReferenceClock

CLOCK = ReferenceClock(now=datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC))
TEXT_CONTRACT = resultseal.load_contract(
    {
        "schema_version": "1",
        "claim_type": "found",
        "required_fields": [],
        "freshness": {"mode": "not_required"},
        "source_ref": "fixture://directory",
        "target_ref": "customer:42",
    }
)


def mcp(**overrides: JsonValue) -> dict[str, JsonValue]:
    base: dict[str, JsonValue] = {
        "kind": "mcp",
        "source_ref": "fixture://directory",
        "target_ref": "customer:42",
        "structuredContent": {"customer_id": "42", "name": "Ada"},
    }
    base.update(overrides)
    return base


def test_structured_content_is_payload() -> None:
    result = normalize(mcp(), CLOCK)
    assert result.payload == {"customer_id": "42", "name": "Ada"}
    assert result.envelope.transport_state is TransportState.TRANSPORTED


def test_empty_structured_object_is_not_not_found() -> None:
    result = normalize(mcp(structuredContent={}), CLOCK)
    assert result.envelope.truth_state is TruthState.OBSERVED
    assert result.payload == {}  # rules classify it empty; adapter does not


def test_is_error_conflict_marks_protocol_conflict() -> None:
    result = normalize(
        mcp(structuredContent={"status": "updated"}, isError=True), CLOCK
    )
    assert result.envelope.metadata.get("protocol_conflict") is True
    # The envelope stays structural; the rules engine blocks on the conflict.


def test_is_error_false_is_not_a_conflict() -> None:
    result = normalize(mcp(isError=False), CLOCK)
    assert "protocol_conflict" not in result.envelope.metadata


def test_error_in_either_spelling_overrides_success_text() -> None:
    raw = mcp(isError=False, is_error=True, structuredContent=None, text="{broken")
    checked = resultseal.check(raw, TEXT_CONTRACT, now=CLOCK.now)
    assert checked.reason_codes == ("PROTOCOL_CONFLICT",)


@pytest.mark.parametrize(
    "fields",
    [
        {"resultType": "input_required", "isError": False},
        {"result_type": "future"},
        {"resultType": "", "result_type": "complete"},
        {"resultType": "complete", "result_type": "input_required"},
        {"resultType": "input_required", "structuredContent": None, "text": "{broken"},
    ],
)
def test_only_complete_mcp_results_can_seal(fields: dict[str, JsonValue]) -> None:
    checked = resultseal.check(mcp(**fields), TEXT_CONTRACT, now=CLOCK.now)
    assert checked.truth_state is TruthState.UNKNOWN
    assert checked.reason_codes == ("PROTOCOL_CONFLICT",)


@pytest.mark.parametrize(
    "fields",
    [
        {"is_error": 0},
        {"resultType": None},
        {"resultType": "input_required", "result_type": False},
        {"text": None},
        {"content": None},
        {"content": "Ada"},
        {"content": {"type": "text", "text": "Ada"}},
        {"content": [None]},
        {"content": [{"text": "Ada"}]},
        {"content": [{"type": False}]},
        {"content": [{"type": " \n"}]},
        {"content": [{"type": "text"}]},
        {"content": [{"type": "text", "text": 1}]},
        {"structured_content": {"customer_id": "99"}},
        {"outputSchema": {}, "output_schema": {"required": ["email"]}},
    ],
)
def test_invalid_fields_cannot_hide_behind_valid_mcp_content(fields: dict[str, JsonValue]) -> None:
    with pytest.raises(SchemaInvalidError):
        resultseal.check(mcp(**fields), TEXT_CONTRACT, now=CLOCK.now)


def test_output_schema_missing_fields_recorded() -> None:
    result = normalize(
        mcp(outputSchema={"required": ["customer_id", "name", "email"]}), CLOCK
    )
    assert result.envelope.metadata.get("missing_schema_fields") == "email"


def test_output_schema_all_present_records_nothing() -> None:
    result = normalize(
        mcp(outputSchema={"required": ["customer_id"]}), CLOCK
    )
    assert "missing_schema_fields" not in result.envelope.metadata


def test_text_content_fallback() -> None:
    result = normalize(mcp(structuredContent=None, text="plain answer"), CLOCK)
    assert result.payload == "plain answer"


def test_missing_source_rejected() -> None:
    raw = mcp()
    del raw["source_ref"]
    with pytest.raises(SchemaInvalidError):
        normalize(raw, CLOCK)


def content_result(content: list[JsonValue], **overrides: JsonValue) -> dict[str, JsonValue]:
    """A CallToolResult exactly as an MCP client returns it."""
    raw = mcp(structuredContent=None, content=content, isError=False)
    del raw["structuredContent"]
    raw.update(overrides)
    return raw


def test_json_text_and_structured_payload_have_the_same_content_hash() -> None:
    raw = content_result([{"type": "text", "text": '{"customer_id": "42"}'}])
    result = normalize(raw, CLOCK)
    assert result.payload == {"customer_id": "42"}
    flat = normalize(mcp(structuredContent=None, text='  {"customer_id":"42"}'), CLOCK)
    structured = normalize(mcp(structuredContent={"customer_id": "42"}, text="{bad"), CLOCK)
    assert result.envelope.content_hash == flat.envelope.content_hash
    assert result.envelope.content_hash == structured.envelope.content_hash


@pytest.mark.parametrize("text", ["[]", " {}", "\n [ ]"])
def test_empty_json_text_is_empty_even_without_required_fields(text: str) -> None:
    raw = content_result([{"type": "text", "text": text}])
    result = resultseal.check(raw, TEXT_CONTRACT, now=CLOCK.now)
    assert result.truth_state is TruthState.EMPTY
    assert not result.sealed


@pytest.mark.parametrize("text", ["{bad", " [1,", '{"id":1,"id":2}', '{"id":NaN}'])
def test_malformed_json_text_is_rejected_unless_the_tool_reported_failure(text: str) -> None:
    raw = mcp(structuredContent=None, text=text)
    with pytest.raises(ParseFailedError):
        resultseal.check(raw, TEXT_CONTRACT, now=CLOCK.now)
    raw["isError"] = True
    result = resultseal.check(raw, TEXT_CONTRACT, now=CLOCK.now)
    assert result.reason_codes == ("PROTOCOL_CONFLICT",)


def test_nested_json_text_uses_document_limits() -> None:
    raw = mcp(structuredContent=None, text="[" * 80 + "1" + "]" * 80)
    with pytest.raises(LimitExceededError):
        resultseal.check(raw, TEXT_CONTRACT, now=CLOCK.now)


def test_json_array_cannot_satisfy_top_level_object_fields() -> None:
    raw = mcp(structuredContent=None, text='[{"id":42}]', outputSchema={"required": ["id"]})
    result = resultseal.check(raw, TEXT_CONTRACT, now=CLOCK.now)
    assert result.payload == [{"id": 42}]
    assert result.reason_codes == ("MISSING_REQUIRED_FIELD",)


def test_content_detection_preserves_other_adapters_and_domain_data() -> None:
    blocks: list[JsonValue] = [{"type": "text", "text": "Ada"}]
    assert infer_kind({"content": blocks}) == "mcp"
    assert infer_kind({"content": blocks, "result_type": "complete"}) == "mcp"
    assert infer_kind({"resultType": "input_required", "requestState": "pending"}) == "mcp"
    assert infer_kind({"result_type": "domain value"}) == "json"
    assert infer_kind({"content": blocks, "status_code": 500}) == "http_json"
    assert infer_kind({"content": blocks, "exit_code": 1}) == "stdio"
    assert infer_kind({"content": blocks, "body": []}) == "json"
    assert infer_kind({"content": blocks, "id": 42}) == "json"
    assert infer_kind({"content": [{"text": "Ada"}]}) == "json"
    assert infer_kind({"text": "Ada"}) == "json"


def test_content_array_joins_text_blocks_and_skips_images() -> None:
    raw = content_result(
        [
            {"type": "text", "text": "Ada"},
            {"type": "image", "data": "aGk=", "mimeType": "image/png"},
            {"type": "text", "text": "Lovelace"},
        ]
    )
    assert normalize(raw, CLOCK).payload == "Ada\nLovelace"


def test_partial_content_cannot_seal_using_only_the_valid_blocks() -> None:
    raw = content_result([{"type": "text", "text": "Ada"}, {"type": "text", "text": None}])
    with pytest.raises(SchemaInvalidError, match="content"):
        resultseal.check(raw, TEXT_CONTRACT, now=CLOCK.now)


def test_content_array_with_text_seals_through_check() -> None:
    raw = content_result([{"type": "text", "text": "Ada"}])
    checked = resultseal.check(raw, TEXT_CONTRACT, now=CLOCK.now)
    assert checked.sealed


def test_empty_content_array_still_blocks_as_empty() -> None:
    checked = resultseal.check(content_result([]), TEXT_CONTRACT, now=CLOCK.now)
    assert not checked.sealed
    assert checked.truth_state is TruthState.EMPTY
    assert checked.reason_codes == ("EMPTY_WITHOUT_NOT_FOUND_SENTINEL",)


def test_content_array_without_text_blocks_is_empty() -> None:
    raw = content_result([{"type": "image", "data": "aGk=", "mimeType": "image/png"}])
    assert normalize(raw, CLOCK).payload is None


def test_is_error_with_content_still_blocks_as_protocol_conflict() -> None:
    raw = content_result([{"type": "text", "text": "upstream failure"}], isError=True)
    checked = resultseal.check(raw, TEXT_CONTRACT, now=CLOCK.now)
    assert not checked.sealed
    assert checked.reason_codes == ("PROTOCOL_CONFLICT",)


def test_flat_text_takes_precedence_over_content() -> None:
    raw = content_result([{"type": "text", "text": "from content"}], text="from text")
    assert normalize(raw, CLOCK).payload == "from text"
