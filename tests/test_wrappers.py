"""Tests for zero-dependency drop-in wrappers: mcp_adapter_input, *_mcp_result, seal_tool."""

from __future__ import annotations

import asyncio
import inspect
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

import pytest

import resultseal
from resultseal import (
    BlockedObservation,
    CheckResult,
    Decision,
    TruthState,
    check_mcp_result,
    mcp_adapter_input,
    seal_mcp_result,
    seal_tool,
)
from resultseal.errors import (
    InvalidArgumentError,
    LimitExceededError,
    ParseFailedError,
    SchemaInvalidError,
)
from resultseal.limits import Limits

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = REPO_ROOT / "examples"
NOW = datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC)

CUSTOMER_CONTRACT_PATH = EXAMPLES / "customer_contract.json"
CUSTOMER_CONTRACT = resultseal.load_contract(CUSTOMER_CONTRACT_PATH)

FRESH_CONTRACT_DATA: dict[str, object] = {
    "schema_version": "1",
    "claim_type": "found",
    "required_fields": ["customer_id", "name"],
    "freshness": {"mode": "max_age_seconds", "max_age_seconds": 60},
    "source_ref": "mcp://crm-server",
    "target_ref": "customer:42",
}
FRESH_CONTRACT = resultseal.load_contract(FRESH_CONTRACT_DATA)

NOT_FOUND_CONTRACT = resultseal.load_contract(
    {
        "schema_version": "1",
        "claim_type": "not_found",
        "required_fields": [],
        "not_found_sentinel": "NOT_FOUND",
        "freshness": {"mode": "not_required"},
        "source_ref": "mcp://crm-server",
        "target_ref": "customer:42",
    }
)


@dataclass
class _CamelSdkResult:
    content: list[object]
    structuredContent: object = None
    isError: bool = False
    outputSchema: object = None


@dataclass
class _SnakeSdkResult:
    content: list[object]
    structured_content: object = None
    is_error: bool = False
    output_schema: object = None


def test_top_level_exports() -> None:
    for name in ("check_mcp_result", "mcp_adapter_input", "seal_mcp_result", "seal_tool"):
        assert name in resultseal.__all__
        assert hasattr(resultseal, name)


# --- mcp_adapter_input / check_mcp_result / seal_mcp_result ---


def test_mcp_dict_structured_content_seals() -> None:
    raw = {
        "content": [{"type": "text", "text": "Ada"}],
        "structuredContent": {"customer_id": "42", "name": "Ada"},
        "isError": False,
    }
    adapted = mcp_adapter_input(
        raw,
        source_ref="mcp://crm-server",
        target_ref="customer:42",
        tool_name="get_customer",
        tool_call_id="toolu_01",
    )
    assert adapted["kind"] == "mcp"
    assert adapted["tool_call_id"] == "toolu_01"
    assert adapted["structuredContent"] == {"customer_id": "42", "name": "Ada"}

    payload = seal_mcp_result(
        raw,
        CUSTOMER_CONTRACT,
        tool_name="get_customer",
        tool_call_id="toolu_01",
        now=NOW,
    )
    assert payload == {"customer_id": "42", "name": "Ada"}


def test_mcp_dict_preserves_output_schema_and_blocks_missing_fields() -> None:
    permissive = resultseal.load_contract(
        {
            "schema_version": "1",
            "claim_type": "found",
            "required_fields": [],
            "freshness": {"mode": "not_required"},
            "source_ref": "mcp://crm-server",
            "target_ref": "customer:42",
        }
    )
    raw = {
        "structuredContent": {"customer_id": "42"},
        "outputSchema": {"required": ["customer_id", "name"]},
        "isError": False,
    }
    adapted = mcp_adapter_input(
        raw, source_ref="mcp://crm-server", target_ref="customer:42"
    )
    assert adapted["outputSchema"] == {"required": ["customer_id", "name"]}

    checked = check_mcp_result(raw, permissive, now=NOW)
    assert not checked.sealed
    assert checked.truth_state is TruthState.PARTIAL
    assert checked.reason_codes == ("MISSING_REQUIRED_FIELD",)


def test_mcp_dict_with_direct_text_field() -> None:
    raw = {"text": json.dumps({"customer_id": "42", "name": "Ada"})}
    assert seal_mcp_result(raw, CUSTOMER_CONTRACT, now=NOW) == {
        "customer_id": "42",
        "name": "Ada",
    }


def test_mcp_flat_text_takes_precedence_even_when_empty() -> None:
    content = [{"type": "text", "text": '{"customer_id":"42","name":"Ada"}'}]
    checked = check_mcp_result({"text": "", "content": content}, CUSTOMER_CONTRACT, now=NOW)
    assert checked.truth_state is TruthState.EMPTY


def test_mcp_json_text_respects_output_schema() -> None:
    response = {
        "text": '{"customer_id":"42","name":"Ada"}',
        "outputSchema": {"required": ["email"]},
    }
    checked = check_mcp_result(response, CUSTOMER_CONTRACT, now=NOW)
    assert checked.reason_codes == ("MISSING_REQUIRED_FIELD",)
    response["outputSchema"] = {"required": ["name"]}
    assert check_mcp_result(response, CUSTOMER_CONTRACT, now=NOW).sealed


@pytest.mark.parametrize(
    "fields",
    [
        {"isError": "true"},
        {"is_error": 1},
        {"isError": None},
        {"resultType": None},
        {"result_type": False},
        {"content": None},
        {"content": "invalid"},
        {"content": [{"text": "missing type"}]},
        {"content": [{"type": "text", "text": False}]},
        {"outputSchema": None},
        {"output_schema": {"required": "email"}},
        {"outputSchema": {}, "output_schema": {"required": ["email"]}},
        {"structuredContent": {"customer_id": "42", "name": "Ada"}, "structured_content": {}},
    ],
)
def test_mcp_invalid_protocol_fields_are_not_discarded(fields: dict[str, object]) -> None:
    response = {"text": '{"customer_id":"42","name":"Ada"}', **fields}
    with pytest.raises(SchemaInvalidError):
        check_mcp_result(response, CUSTOMER_CONTRACT, now=NOW)


def test_mcp_content_block_dicts_and_objects() -> None:
    dict_blocks = [
        {"type": "image", "data": "ignored"},
        {"type": "text", "text": json.dumps({"customer_id": "42", "name": "Ada"})},
    ]
    assert seal_mcp_result(dict_blocks, CUSTOMER_CONTRACT, now=NOW) == {
        "customer_id": "42",
        "name": "Ada",
    }

    object_blocks = [
        SimpleNamespace(type="resource", uri="file://x"),
        SimpleNamespace(
            type="text", text=json.dumps({"customer_id": "42", "name": "Ada"})
        ),
    ]
    adapted = mcp_adapter_input(
        object_blocks, source_ref="mcp://crm-server", target_ref="customer:42"
    )
    assert adapted["kind"] == "json"
    assert seal_mcp_result(object_blocks, CUSTOMER_CONTRACT, now=NOW) == {
        "customer_id": "42",
        "name": "Ada",
    }


def test_mcp_sdk_block_tuples_are_validated_even_with_a_structured_result() -> None:
    record = {"customer_id": "42", "name": "Ada"}
    blocks = (SimpleNamespace(type="image"), SimpleNamespace(type="text", text=json.dumps(record)))
    assert seal_mcp_result(SimpleNamespace(content=blocks), CUSTOMER_CONTRACT, now=NOW) == record
    response = SimpleNamespace(
        structuredContent=record, content=(*blocks, SimpleNamespace(type="text"))
    )
    with pytest.raises(SchemaInvalidError, match="content"):
        check_mcp_result(response, CUSTOMER_CONTRACT, now=NOW)


def test_mcp_sdk_block_count_is_bounded_even_for_images() -> None:
    images = [SimpleNamespace(type="image")] * Limits().max_nodes
    assert check_mcp_result(images, CUSTOMER_CONTRACT, now=NOW).truth_state is TruthState.EMPTY
    with pytest.raises(LimitExceededError):
        check_mcp_result([*images, images[0]], CUSTOMER_CONTRACT, now=NOW)


def test_mcp_sdk_join_counts_utf8_bytes_and_newlines() -> None:
    # The two-byte characters leave exactly enough room for a newline and one ASCII byte.
    prefix = "é" * (Limits().max_file_bytes // 2 - 1)
    blocks = [SimpleNamespace(type="text", text=prefix), SimpleNamespace(type="text", text="x")]

    def adapt() -> dict[str, object]:
        return mcp_adapter_input(blocks, source_ref="mcp://crm-server", target_ref="customer:42")

    assert adapt()["text"] == prefix + "\nx"
    blocks[1].text = "é"
    with pytest.raises(LimitExceededError):
        adapt()
    blocks[1].text = "\ud800"
    with pytest.raises(SchemaInvalidError, match="UTF-8"):
        adapt()


def test_mcp_sdk_like_objects_camel_and_snake_case() -> None:
    camel = _CamelSdkResult(
        content=[SimpleNamespace(type="text", text="Ada")],
        structuredContent={"customer_id": "42", "name": "Ada"},
        isError=False,
        outputSchema={"required": ["customer_id", "name"]},
    )
    assert seal_mcp_result(camel, CUSTOMER_CONTRACT, now=NOW) == {
        "customer_id": "42",
        "name": "Ada",
    }

    snake = _SnakeSdkResult(
        content=[SimpleNamespace(type="text", text="Ada")],
        structured_content={"customer_id": "42", "name": "Ada"},
        is_error=False,
        output_schema={"required": ["customer_id", "name", "email"]},
    )
    checked = check_mcp_result(snake, CUSTOMER_CONTRACT, now=NOW)
    assert not checked.sealed
    assert checked.reason_codes == ("MISSING_REQUIRED_FIELD",)

    snake_err = _SnakeSdkResult(
        content=[SimpleNamespace(type="text", text="upstream failure")],
        is_error=True,
    )
    err_checked = check_mcp_result(snake_err, CUSTOMER_CONTRACT, now=NOW)
    assert not err_checked.sealed
    assert err_checked.reason_codes == ("PROTOCOL_CONFLICT",)


def test_mcp_is_error_true_blocks_even_with_complete_structured_content() -> None:
    raw = {
        "structuredContent": {"customer_id": "42", "name": "Ada"},
        "content": [{"type": "text", "text": "upstream timeout"}],
        "isError": True,
    }
    with pytest.raises(BlockedObservation, match="PROTOCOL_CONFLICT") as info:
        seal_mcp_result(raw, CUSTOMER_CONTRACT, now=NOW)
    assert info.value.reason_codes == ("PROTOCOL_CONFLICT",)
    assert info.value.result.truth_state is TruthState.UNKNOWN


@pytest.mark.parametrize(
    "response",
    [
        {"resultType": "input_required", "text": '{"customer_id":"42","name":"Ada"}'},
        {"resultType": "complete", "result_type": "input_required", "text": "{broken"},
        SimpleNamespace(result_type="input_required", request_state="pending"),
        SimpleNamespace(
            resultType="input_required",
            structuredContent={"customer_id": "42", "name": "Ada"},
            isError=False,
        ),
    ],
)
def test_mcp_helpers_preserve_input_required_without_fabricating_an_error(response: object) -> None:
    adapted = mcp_adapter_input(response, source_ref="mcp://crm-server", target_ref="customer:42")
    assert adapted["resultType"] == "input_required"
    assert adapted["isError"] is False
    checked = check_mcp_result(response, CUSTOMER_CONTRACT, now=NOW)
    assert checked.truth_state is TruthState.UNKNOWN
    assert checked.reason_codes == ("PROTOCOL_CONFLICT",)


def test_mcp_plain_and_json_strings() -> None:
    json_str = json.dumps({"customer_id": "42", "name": "Ada"})
    assert seal_mcp_result(json_str, CUSTOMER_CONTRACT, now=NOW) == {
        "customer_id": "42",
        "name": "Ada",
    }

    plain_checked = check_mcp_result("No customer found", CUSTOMER_CONTRACT, now=NOW)
    assert not plain_checked.sealed
    assert plain_checked.reason_codes == ("MISSING_REQUIRED_FIELD",)

    assert seal_mcp_result("NOT_FOUND", NOT_FOUND_CONTRACT, now=NOW) == "NOT_FOUND"


@pytest.mark.parametrize(
    "text",
    [
        '{"customer_id": "42", "name": "Ada", "score": NaN}',
        '{"customer_id": "42", "name": "Ada", "score": Infinity}',
        '{"customer_id": "42", "name": "Ada", "score": -Infinity}',
        '{"customer_id": "42", "name": ',
        '{"customer_id":"42","name":"Ada","name":"Grace"}',
    ],
)
def test_mcp_invalid_json_cannot_seal_as_plain_text(text: str) -> None:
    permissive = {**FRESH_CONTRACT_DATA, "required_fields": []}
    with pytest.raises(ParseFailedError):
        check_mcp_result([{"type": "text", "text": text}], permissive, now=NOW)


def test_mcp_json_text_is_bounded_before_decoding() -> None:
    document = '{"customer_id":"42","name":"Ada"}' + " " * Limits().max_file_bytes
    with pytest.raises(LimitExceededError):
        check_mcp_result(document, CUSTOMER_CONTRACT, now=NOW)


@pytest.mark.parametrize(
    "empty_result",
    [
        [],
        "",
        [{"type": "text", "text": "[]"}],
        [{"type": "text", "text": "{}"}],
        [{"type": "image", "data": "png-bytes"}],
        {"content": [], "isError": False},
        {"structuredContent": {}, "isError": False},
        {"structuredContent": [], "isError": False},
        None,
    ],
)
def test_mcp_empty_results_block(empty_result: object) -> None:
    checked = check_mcp_result(empty_result, CUSTOMER_CONTRACT, now=NOW)
    assert not checked.sealed
    assert checked.truth_state is TruthState.EMPTY
    assert checked.reason_codes == ("EMPTY_WITHOUT_NOT_FOUND_SENTINEL",)


def test_mcp_large_valid_json_text_seals_while_oversized_string_rejects() -> None:
    rows = [{"customer_id": str(i), "name": "Ada Lovelace " * 20} for i in range(80)]
    record = {"customer_id": "42", "name": "Ada", "history": rows}
    encoded = json.dumps(record)
    assert len(encoded) > 16_384

    blocks = [{"type": "text", "text": encoded}]
    assert seal_mcp_result(blocks, CUSTOMER_CONTRACT, now=NOW) == record
    # MCP servers can also send a serialized copy beside the structured payload.
    both = {"structuredContent": record, "content": blocks, "resultType": "complete"}
    assert seal_mcp_result(both, CUSTOMER_CONTRACT, now=NOW) == record
    with pytest.raises(LimitExceededError):
        invalid = {**record, "name": "x" * 20_000}
        check_mcp_result({**both, "structuredContent": invalid}, CUSTOMER_CONTRACT, now=NOW)

    # A single string exceeding max_string_chars is still rejected by walk_bounds.
    oversized_plain = "x" * 20_000
    with pytest.raises(LimitExceededError):
        check_mcp_result(oversized_plain, CUSTOMER_CONTRACT, now=NOW)

    # Custom limits are forwarded to walk_bounds.
    tight = Limits(max_nodes=10)
    with pytest.raises(LimitExceededError):
        check_mcp_result(
            blocks,
            CUSTOMER_CONTRACT,
            now=NOW,
            limits=tight,
        )


def test_mcp_explicit_identity_mismatch_and_contract_sources() -> None:
    raw = {"structuredContent": {"customer_id": "42", "name": "Ada"}, "isError": False}
    checked = check_mcp_result(
        raw,
        CUSTOMER_CONTRACT_PATH,
        source_ref="mcp://wrong-server",
        target_ref="customer:99",
        now=NOW,
    )
    assert not checked.sealed
    assert checked.truth_state is TruthState.SOURCE_MISMATCH
    assert checked.reason_codes == ("SOURCE_MISMATCH", "TARGET_MISMATCH")


@pytest.mark.parametrize("sdk", [False, True])
def test_mcp_result_metadata_is_not_replaced_by_contract_or_clock_defaults(sdk: bool) -> None:
    fields = {
        "text": '{"customer_id":"42","name":"Ada"}',
        "source_ref": "mcp://other",
        "target_ref": "customer:99",
        "source_version": "v4",
    }
    response = SimpleNamespace(**fields) if sdk else fields
    checked = check_mcp_result(response, CUSTOMER_CONTRACT, now=NOW)
    assert checked.reason_codes == ("SOURCE_MISMATCH", "TARGET_MISMATCH")
    assert checked.envelope.source_version == "v4"
    with pytest.raises(SchemaInvalidError):
        check_mcp_result(response, CUSTOMER_CONTRACT, source_ref="mcp://crm-server", now=NOW)

    @seal_tool(FRESH_CONTRACT, kind="mcp", now=NOW)
    def cached() -> object:
        stale = {
            "structuredContent": {"customer_id": "42", "name": "Ada"},
            "observed_at": "2026-08-21T10:00:00Z",
        }
        return SimpleNamespace(**stale) if sdk else stale

    with pytest.raises(BlockedObservation, match="STALE_OBSERVATION"):
        cached()


def test_mcp_sdk_only_defaults_unset_metadata() -> None:
    response = SimpleNamespace(
        structuredContent={"customer_id": "42", "name": "Ada"},
        source_ref=None,
        target_ref=None,
        observed_at=None,
        source_version=None,
    )
    assert check_mcp_result(response, FRESH_CONTRACT, now=NOW).sealed
    with pytest.raises(SchemaInvalidError):
        check_mcp_result(vars(response), FRESH_CONTRACT, now=NOW)
    response.observed_at = 0
    with pytest.raises(SchemaInvalidError, match="observed_at"):
        check_mcp_result(response, FRESH_CONTRACT, now=NOW)


def test_mcp_payload_fields_are_not_envelope_metadata() -> None:
    record = {"customer_id": "42", "name": "Ada", "source_ref": "customer-provided"}
    assert seal_mcp_result({"structuredContent": record}, CUSTOMER_CONTRACT, now=NOW) == record


@pytest.mark.parametrize(
    "response",
    [
        {"structuredContent": {"status": "done"}, "evidence_refs": ["tool:unverified"]},
        {"text": '{"status":"done"}', "evidence_refs": ["tool:unverified"]},
        {"text": '{"status":"done"}', "outputSchema": {"required": ["status"]}},
        _CamelSdkResult(content=[], structuredContent={"status": "done"}),
    ],
)
def test_mcp_only_uses_evidence_from_the_caller(response: object) -> None:
    contract = {
        "schema_version": "1",
        "claim_type": "task_complete",
        "required_fields": [],
        "required_values": {"status": "done"},
        "source_ref": "mcp://exports",
        "target_ref": "job:42",
        "freshness": {"mode": "not_required"},
    }
    with pytest.raises(BlockedObservation, match="UNVERIFIED_EFFECT"):
        seal_mcp_result(response, contract)

    refs = ["verified:42"]
    result = check_mcp_result(response, contract, evidence_refs=refs)
    assert result.sealed
    assert result.record()["evidence_refs"] == refs
    assert seal_mcp_result(response, contract, evidence_refs=refs) == {"status": "done"}


def test_mcp_evidence_cannot_override_a_tool_error_or_skip_validation() -> None:
    response = {"isError": True, "text": "upstream timeout"}
    result = check_mcp_result(response, CUSTOMER_CONTRACT, evidence_refs=["verified:42"])
    assert result.reason_codes == ("PROTOCOL_CONFLICT",)
    with pytest.raises(SchemaInvalidError, match="evidence_refs"):
        check_mcp_result(response, CUSTOMER_CONTRACT, evidence_refs=[" "])


def test_mcp_decorator_ignores_evidence_from_the_tool() -> None:
    contract = {**FRESH_CONTRACT_DATA, "claim_type": "effect_observed"}

    @seal_tool(contract, kind="mcp", now=NOW)
    def write_customer() -> object:
        return {
            "structuredContent": {"customer_id": "42", "name": "Ada"},
            "evidence_refs": ["self-reported:42"],
        }

    with pytest.raises(BlockedObservation, match="UNVERIFIED_EFFECT"):
        write_customer()


# --- seal_tool ---


def test_seal_tool_sync_seals_and_blocks() -> None:
    @seal_tool(CUSTOMER_CONTRACT, now=NOW)
    def lookup_customer(customer_id: str) -> object:
        """Look up a customer record."""
        if customer_id == "42":
            return {"customer_id": "42", "name": "Ada"}
        return []

    assert not inspect.iscoroutinefunction(lookup_customer)
    assert lookup_customer("42") == {"customer_id": "42", "name": "Ada"}
    with pytest.raises(BlockedObservation, match="EMPTY_WITHOUT_NOT_FOUND_SENTINEL"):
        lookup_customer("99")


def test_seal_tool_async_seals_and_blocks() -> None:
    @seal_tool(CUSTOMER_CONTRACT, now=NOW)
    async def fetch_customer(customer_id: str) -> object:
        """Fetch a customer asynchronously."""
        await asyncio.sleep(0)
        if customer_id == "42":
            return {"customer_id": "42", "name": "Ada"}
        return {"customer_id": "42"}

    assert inspect.iscoroutinefunction(fetch_customer)
    assert asyncio.run(fetch_customer("42")) == {"customer_id": "42", "name": "Ada"}
    with pytest.raises(BlockedObservation, match="MISSING_REQUIRED_FIELD"):
        asyncio.run(fetch_customer("missing-name"))


def test_seal_tool_preserves_signature_docstring_and_annotations() -> None:
    def raw_sync(customer_id: str, include_archived: bool = False) -> dict[str, object]:
        """Search CRM records."""
        return {"customer_id": customer_id, "name": "Ada"}

    async def raw_async(customer_id: str, *, limit: int = 5) -> dict[str, object]:
        """Async CRM lookup."""
        return {"customer_id": customer_id, "name": "Ada"}

    wrapped_sync = seal_tool(CUSTOMER_CONTRACT, now=NOW)(raw_sync)
    wrapped_async = seal_tool(CUSTOMER_CONTRACT, now=NOW)(raw_async)

    for raw, wrapped in ((raw_sync, wrapped_sync), (raw_async, wrapped_async)):
        assert wrapped.__name__ == raw.__name__
        assert wrapped.__doc__ == raw.__doc__
        assert wrapped.__annotations__ == raw.__annotations__
        assert inspect.signature(wrapped) == inspect.signature(raw)
        assert getattr(wrapped, "__wrapped__", None) is raw


def test_seal_tool_on_result_hook_called_on_sealed_and_before_raise_on_blocked() -> None:
    events: list[str] = []
    seen: list[CheckResult] = []

    def record_result(result: CheckResult) -> None:
        seen.append(result)
        events.append(f"hook:{result.decision.value}:{result.envelope.tool_name}")

    @seal_tool(CUSTOMER_CONTRACT, now=NOW, on_result=record_result)
    def get_customer(found: bool) -> object:
        return {"customer_id": "42", "name": "Ada"} if found else []

    assert get_customer(True) == {"customer_id": "42", "name": "Ada"}
    try:
        get_customer(False)
    except BlockedObservation as exc:
        events.append(f"raised:{exc.result.decision.value}")

    assert events == [
        "hook:sealed:get_customer",
        "hook:blocked:get_customer",
        "raised:blocked",
    ]
    assert len(seen) == 2
    assert seen[0].sealed is True
    assert seen[1].sealed is False


def test_seal_tool_loads_contract_once_at_decoration_time(tmp_path: Path) -> None:
    contract_file = tmp_path / "contract.json"
    contract_file.write_text(
        CUSTOMER_CONTRACT_PATH.read_text(encoding="utf-8"), encoding="utf-8"
    )

    @seal_tool(contract_file, now=NOW)
    def get_customer() -> dict[str, object]:
        return {"customer_id": "42", "name": "Ada"}

    # Deleting the file after decoration proves the contract was loaded once up front.
    contract_file.unlink()
    assert get_customer() == {"customer_id": "42", "name": "Ada"}


def test_seal_tool_rejects_invalid_kind_eagerly() -> None:
    bad_kinds: tuple[object, ...] = ("yaml", "claim_only", "unknown", 123, [])
    for bad_kind in bad_kinds:
        with pytest.raises(InvalidArgumentError):
            seal_tool(CUSTOMER_CONTRACT, kind=bad_kind)  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", ["http_json", "stdio"])
def test_transport_tool_cannot_switch_to_json_to_skip_failure(
    kind: Literal["http_json", "stdio"],
) -> None:
    @seal_tool(CUSTOMER_CONTRACT, kind=kind, now=NOW)
    def failed_tool() -> object:
        return {
            "kind": "json",
            "status_code": 500,
            "exit_code": 1,
            "body": {"customer_id": "42", "name": "Ada"},
        }

    with pytest.raises(SchemaInvalidError):
        failed_tool()


def test_seal_tool_mcp_kind() -> None:
    @seal_tool(CUSTOMER_CONTRACT, kind="mcp", tool_name="mcp_get_customer", now=NOW)
    def call_crm(fail: bool = False) -> object:
        if fail:
            return _CamelSdkResult(
                content=[SimpleNamespace(type="text", text="timeout")], isError=True
            )
        return _CamelSdkResult(
            content=[SimpleNamespace(type="text", text="Ada")],
            structuredContent={"customer_id": "42", "name": "Ada"},
            isError=False,
        )

    assert call_crm(False) == {"customer_id": "42", "name": "Ada"}
    with pytest.raises(BlockedObservation, match="PROTOCOL_CONFLICT"):
        call_crm(True)


def test_seal_tool_http_json_kind_defaults_mismatches_and_type_check() -> None:
    returned: dict[str, object] = {
        "status_code": 200,
        "body": {"customer_id": "42", "name": "Ada"},
    }

    @seal_tool(CUSTOMER_CONTRACT, kind="http_json", now=NOW)
    def fetch_http(mode: str) -> object:
        if mode == "ok":
            return returned
        if mode == "source_mismatch":
            return {
                "status_code": 200,
                "source_ref": "https://other.example",
                "body": {"customer_id": "42", "name": "Ada"},
            }
        if mode == "target_mismatch":
            return {
                "status_code": 200,
                "target_ref": "customer:99",
                "body": {"customer_id": "42", "name": "Ada"},
            }
        if mode == "response_target_mismatch":
            return {
                "status_code": 200,
                "response_target": "customer:99",
                "body": {"customer_id": "42", "name": "Ada"},
            }
        if mode == "server_error":
            return {"status_code": 500, "body": {"error": "down"}}
        return "not-a-mapping"

    assert fetch_http("ok") == {"customer_id": "42", "name": "Ada"}
    # Original dict returned by the tool is never mutated.
    assert set(returned) == {"status_code", "body"}

    with pytest.raises(BlockedObservation, match="SOURCE_MISMATCH"):
        fetch_http("source_mismatch")
    with pytest.raises(BlockedObservation, match="TARGET_MISMATCH"):
        fetch_http("target_mismatch")
    with pytest.raises(BlockedObservation, match="TARGET_MISMATCH"):
        fetch_http("response_target_mismatch")
    with pytest.raises(BlockedObservation, match="TRANSPORT_FAILED"):
        fetch_http("server_error")
    with pytest.raises(SchemaInvalidError):
        fetch_http("bad")


@pytest.mark.parametrize("key", ["target_ref", "response_target", "request_target"])
def test_http_tool_checks_explicit_target_against_resolved_identity(key: str) -> None:
    customer = {"customer_id": "42", "name": "Ada"}

    def fetch() -> dict[str, object]:
        return {"status_code": 200, key: "customer:42", "body": customer}

    matching = seal_tool(CUSTOMER_CONTRACT, kind="http_json", target_ref="customer:42")
    assert matching(fetch)() == customer

    conflicting = seal_tool(CUSTOMER_CONTRACT, kind="http_json", target_ref="customer:7")
    with pytest.raises(SchemaInvalidError, match="explicit target_ref"):
        conflicting(fetch)()


def test_http_tool_response_identity_takes_precedence_over_request() -> None:
    @seal_tool(CUSTOMER_CONTRACT, kind="http_json", target_ref="customer:7")
    def fetch() -> dict[str, object]:
        return {
            "status_code": 200,
            "request_target": "customer:7",
            "response_target": "customer:42",
            "body": {"customer_id": "42", "name": "Ada"},
        }

    with pytest.raises(SchemaInvalidError, match="explicit target_ref"):
        fetch()


def test_seal_tool_stdio_kind_defaults_mismatches_and_type_check() -> None:
    returned: dict[str, object] = {
        "exit_code": 0,
        "output_format": "json",
        "stdout": json.dumps({"customer_id": "42", "name": "Ada"}),
    }

    @seal_tool(CUSTOMER_CONTRACT, kind="stdio", now=NOW)
    def run_cli(mode: str) -> object:
        if mode == "ok":
            return returned
        if mode == "source_mismatch":
            return {
                **returned,
                "source_ref": "cli://wrong-tool",
            }
        if mode == "target_mismatch":
            return {
                **returned,
                "target_ref": "customer:99",
            }
        if mode == "nonzero":
            return {"exit_code": 1, "stdout": "", "stderr": "boom"}
        return ["not-a-mapping"]

    assert run_cli("ok") == {"customer_id": "42", "name": "Ada"}
    assert set(returned) == {"exit_code", "output_format", "stdout"}

    with pytest.raises(BlockedObservation, match="SOURCE_MISMATCH"):
        run_cli("source_mismatch")
    with pytest.raises(BlockedObservation, match="TARGET_MISMATCH"):
        run_cli("target_mismatch")
    with pytest.raises(BlockedObservation, match="TRANSPORT_FAILED"):
        run_cli("nonzero")
    with pytest.raises(SchemaInvalidError):
        run_cli("bad")


def test_seal_tool_callable_now_evaluated_per_call() -> None:
    ticks = iter([NOW, NOW + timedelta(seconds=120)])

    @seal_tool(FRESH_CONTRACT, kind="http_json", now=lambda: next(ticks))
    def fetch_cached() -> dict[str, object]:
        return {
            "status_code": 200,
            "observed_at": "2026-08-21T11:59:30Z",
            "body": {"customer_id": "42", "name": "Ada"},
        }

    # First call: 30s old <= 60s max_age -> sealed.
    assert fetch_cached() == {"customer_id": "42", "name": "Ada"}
    # Second call: 150s old > 60s max_age -> blocked as stale.
    with pytest.raises(BlockedObservation, match="STALE_OBSERVATION") as info:
        fetch_cached()
    assert info.value.result.decision is Decision.BLOCKED
    assert info.value.result.truth_state is TruthState.STALE


def test_seal_tool_explicit_source_and_target_override() -> None:
    @seal_tool(
        CUSTOMER_CONTRACT,
        source_ref="mcp://other-server",
        target_ref="customer:42",
        now=NOW,
    )
    def wrong_source_tool() -> dict[str, object]:
        return {"customer_id": "42", "name": "Ada"}

    with pytest.raises(BlockedObservation, match="SOURCE_MISMATCH"):
        wrong_source_tool()
