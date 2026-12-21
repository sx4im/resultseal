"""Unit tests for contract scaffolding: templates, sample inference, and path-safe writing."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

import resultseal
from resultseal.errors import (
    ContractInvalidError,
    InvalidArgumentError,
    LimitExceededError,
    ParseFailedError,
    PathEscapeError,
    SchemaInvalidError,
)
from resultseal.models import ClaimType, Contract, Decision
from resultseal.scaffold import (
    CONTRACT_SCHEMA_URL,
    default_contract_path,
    get_template,
    infer_contract,
    infer_tool_name,
    list_templates,
    render_template,
    validate_tool_name,
    write_contract_file,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = REPO_ROOT / "examples"


# --------------------------------------------------------------- templates --


def test_list_templates_contains_all_built_ins() -> None:
    assert list_templates() == (
        "github-issue",
        "github-pr",
        "http-json",
        "not-found",
        "postgres-query",
    )


def test_generated_schema_hint_points_to_repository_schema() -> None:
    doc = json.loads(render_template("github-issue"))
    assert doc["$schema"] == (
        "https://raw.githubusercontent.com/sx4im/resultseal/master/schemas/contract.v1.json"
    )


@pytest.mark.parametrize(
    (
        "name",
        "default_tool",
        "claim_type",
        "required_fields",
        "source_ref",
        "target_ref",
        "sentinel",
    ),
    [
        (
            "github-issue",
            "mcp__github__get_issue",
            "found",
            ["number", "title", "state"],
            "mcp://github",
            "github:issue",
            None,
        ),
        (
            "github-pr",
            "mcp__github__get_pull_request",
            "found",
            ["number", "title", "state", "head"],
            "mcp://github",
            "github:pull_request",
            None,
        ),
        (
            "postgres-query",
            "mcp__postgres__query",
            "read_complete",
            ["rows"],
            "mcp://postgres",
            "postgres:query",
            None,
        ),
        (
            "http-json",
            "mcp__http__request",
            "found",
            ["id"],
            "http://api.example.invalid",
            "http:resource",
            None,
        ),
        (
            "not-found",
            "mcp__crm__find_record",
            "not_found",
            [],
            "mcp://service",
            "service:record",
            "NOT_FOUND",
        ),
    ],
)
def test_render_template_defaults(
    name: str,
    default_tool: str,
    claim_type: str,
    required_fields: list[str],
    source_ref: str,
    target_ref: str,
    sentinel: str | None,
) -> None:
    spec = get_template(name)
    assert spec.default_tool == default_tool

    text = render_template(name)
    assert text.endswith("\n")
    doc = json.loads(text)
    assert text == json.dumps(doc, indent=2, sort_keys=True) + "\n"
    assert doc["$schema"] == CONTRACT_SCHEMA_URL
    assert doc["schema_version"] == "1"
    assert doc["claim_type"] == claim_type
    assert doc["required_fields"] == required_fields
    assert doc["freshness"] == {"mode": "not_required"}
    assert doc["source_ref"] == source_ref
    assert doc["target_ref"] == target_ref
    assert doc.get("not_found_sentinel") == sentinel
    assert "effect_evidence_required" not in doc

    parsed = Contract.from_dict(doc)
    assert parsed.claim_type is ClaimType(claim_type)


def test_render_template_overrides_and_tool_derivation() -> None:
    text = render_template("http-json", tool_name="mcp__billing__get_invoice")
    doc = json.loads(text)
    assert doc["source_ref"] == "mcp://billing"
    assert doc["target_ref"] == "billing:get_invoice"

    plain_text = render_template("http-json", tool_name="fetch_invoice")
    plain_doc = json.loads(plain_text)
    assert plain_doc["source_ref"] == "fetch_invoice"
    assert plain_doc["target_ref"] == "fetch_invoice"

    explicit = render_template(
        "github-issue",
        tool_name="mcp__ghe__get_issue",
        claim_type="effect_observed",
        source_ref="mcp://ghe-prod",
        target_ref="ghe:issue",
        not_found_sentinel="MISSING",
    )
    explicit_doc = json.loads(explicit)
    assert explicit_doc["claim_type"] == "effect_observed"
    assert explicit_doc["effect_evidence_required"] is True
    assert explicit_doc["source_ref"] == "mcp://ghe-prod"
    assert explicit_doc["target_ref"] == "ghe:issue"
    assert explicit_doc["not_found_sentinel"] == "MISSING"


def test_render_template_errors() -> None:
    with pytest.raises(InvalidArgumentError):
        render_template("does-not-exist")
    with pytest.raises(ContractInvalidError):
        render_template("github-issue", claim_type="bogus")
    with pytest.raises(PathEscapeError):
        render_template("github-issue", tool_name="../evil")


# --------------------------------------------------------------- inference --


def test_infer_contract_bare_dict_and_multi_sample_intersection() -> None:
    text = infer_contract(
        [
            {"title": "Bug", "number": 1, "state": "open", "assignee": "ada"},
            {"number": 2, "state": "closed", "title": "Fix", "milestone": "v1"},
        ],
        tool_name="mcp__github__get_issue",
    )
    doc = json.loads(text)
    assert text == json.dumps(doc, indent=2, sort_keys=True) + "\n"
    assert doc["$schema"] == CONTRACT_SCHEMA_URL
    assert doc["schema_version"] == "1"
    assert doc["claim_type"] == "found"
    assert doc["required_fields"] == ["number", "state", "title"]
    assert doc["freshness"] == {"mode": "not_required"}
    assert doc["source_ref"] == "mcp://github"
    assert doc["target_ref"] == "github:get_issue"


def test_infer_contract_bare_dict_with_domain_kind_body_and_content_fields() -> None:
    sample = {
        "kind": "Deployment",
        "body": "rollout complete",
        "content": "manifest",
        "status_code": 200,
        "id": "dep-1",
    }
    doc = json.loads(infer_contract([sample], tool_name="deploy_status"))
    assert doc["required_fields"] == ["body", "content", "id", "kind", "status_code"]
    assert doc["source_ref"] == "deploy_status"
    assert doc["target_ref"] == "deploy_status"


def test_infer_contract_non_dict_payloads_produce_empty_required_fields() -> None:
    array_doc = json.loads(infer_contract([[{"id": 1}, {"id": 2}]], tool_name="mcp__db__list"))
    assert array_doc["required_fields"] == []
    assert array_doc["source_ref"] == "mcp://db"
    assert array_doc["target_ref"] == "db:list"

    mixed_doc = json.loads(infer_contract([{"id": 1}, ["item"]], tool_name="mcp__db__list"))
    assert mixed_doc["required_fields"] == []

    scalar_doc = json.loads(infer_contract(["ok"], tool_name="ping"))
    assert scalar_doc["required_fields"] == []


def test_infer_contract_key_length_filter_and_64_cap() -> None:
    huge: dict[str, object] = {f"k{i:03d}": i for i in range(80)}
    huge[""] = "empty-key"
    huge["x" * 257] = "too-long"
    doc = json.loads(infer_contract([huge], tool_name="big_tool"))
    assert len(doc["required_fields"]) == 64
    assert doc["required_fields"] == [f"k{i:03d}" for i in range(64)]


def test_infer_contract_mcp_adapter_and_raw_mcp_shapes() -> None:
    raw_content = {
        "content": [{"type": "text", "text": json.dumps({"customer_id": "42", "name": "Ada"})}],
        "isError": False,
    }
    doc = json.loads(infer_contract([raw_content], tool_name="mcp__crm__get_customer"))
    assert doc["required_fields"] == ["customer_id", "name"]
    assert doc["source_ref"] == "mcp://crm"
    assert doc["target_ref"] == "crm:get_customer"

    plain_mcp = {"content": [{"type": "text", "text": "Record archived"}]}
    plain_doc = json.loads(infer_contract([plain_mcp], tool_name="mcp__crm__archive"))
    assert plain_doc["required_fields"] == []

    adapter_mcp = json.loads((EXAMPLES / "mcp_result.json").read_text(encoding="utf-8"))
    inferred_text = infer_contract([adapter_mcp])
    inferred_doc = json.loads(inferred_text)
    assert inferred_doc["required_fields"] == ["customer_id", "name"]
    assert inferred_doc["source_ref"] == "mcp://crm-server"
    assert inferred_doc["target_ref"] == "customer:42"
    assert infer_tool_name([adapter_mcp]) == "get_customer"

    contract = Contract.from_dict(inferred_doc)
    result = resultseal.check(
        adapter_mcp, contract, now=datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC)
    )
    assert result.decision is Decision.SEALED


def test_infer_mcp_uses_flat_text_before_content_blocks() -> None:
    sample = {
        "kind": "mcp",
        "text": '{"id": 1}',
        "content": [{"type": "text", "text": '{"other": 2}'}],
    }
    assert json.loads(infer_contract([sample]))["required_fields"] == ["id"]


@pytest.mark.parametrize(
    "fields",
    [
        {"content": [{"type": "text", "text": '{"id":42}'}]},
        {"kind": "mcp", "text": '{"id":42}'},
        {"resultType": "complete", "text": '{"id":42}'},
        {"content": [{"type": "text", "text": '{"id":42}'}], "result_type": "complete"},
        {"outputSchema": {"required": ["id"]}, "text": '{"id":42}'},
        {"kind": "mcp", "output_schema": {"required": ["id"]}, "text": '{"id":42}'},
        {"kind": "mcp", "structured_content": {"id": 42}, "text": "{"},
    ],
)
def test_mcp_sample_passes_the_contract_it_generated(fields: dict[str, object]) -> None:
    sample = {"source_ref": "mcp://crm", "target_ref": "customer:42", **fields}
    contract = resultseal.load_contract(json.loads(infer_contract([sample])))
    assert contract.required_fields == ("id",)
    assert resultseal.seal(sample, contract) == {"id": 42}


@pytest.mark.parametrize("text", [" [1,", '{"id":1,"id":2}'])
def test_inference_rejects_invalid_json_looking_mcp_text(text: str) -> None:
    with pytest.raises(ParseFailedError):
        infer_contract([{"kind": "mcp", "text": text}])


def test_inference_needs_explicit_format_for_json_stdout() -> None:
    sample = {"exit_code": 0, "stdout": '{"id":42}'}
    with pytest.raises(SchemaInvalidError, match="output_format"):
        infer_contract([sample])
    doc = json.loads(infer_contract([{**sample, "output_format": "json"}]))
    assert doc["required_fields"] == ["id"]


def test_infer_contract_http_json_stdio_and_yaml_adapters() -> None:
    http_sample = {
        "kind": "http_json",
        "status_code": 200,
        "source_ref": "https://api.example.invalid",
        "response_target": "order:99",
        "body": json.dumps({"order_id": "99", "total": 12}),
    }
    http_doc = json.loads(infer_contract([http_sample]))
    assert http_doc["required_fields"] == ["order_id", "total"]
    assert http_doc["source_ref"] == "https://api.example.invalid"
    assert http_doc["target_ref"] == "order:99"

    json_sample = {
        "kind": "json",
        "tool_name": "mcp__store__get",
        "body": {"sku": "abc", "stock": 4},
    }
    json_doc = json.loads(infer_contract([json_sample]))
    assert json_doc["required_fields"] == ["sku", "stock"]
    assert json_doc["source_ref"] == "mcp://store"
    assert json_doc["target_ref"] == "store:get"

    stdio_sample = {
        "kind": "stdio",
        "exit_code": 0,
        "output_format": "json",
        "tool_name": "run_check",
        "stdout": json.dumps({"passed": True, "count": 3}),
    }
    stdio_doc = json.loads(infer_contract([stdio_sample]))
    assert stdio_doc["required_fields"] == ["count", "passed"]
    assert stdio_doc["source_ref"] == "run_check"

    stdio_text_sample = {"exit_code": 0, "stdout": "ok"}
    assert json.loads(infer_contract([stdio_text_sample]))["required_fields"] == []

    yaml_sample = {"kind": "yaml", "tool_name": "load_cfg", "value": "env: prod\nreplicas: 2\n"}
    yaml_doc = json.loads(infer_contract([yaml_sample]))
    assert yaml_doc["required_fields"] == ["env", "replicas"]


def test_infer_contract_inconsistent_tool_names_and_effect_claims() -> None:
    samples = [
        {"kind": "json", "tool_name": "mcp__a__one", "body": {"id": 1}},
        {"kind": "json", "tool_name": "mcp__b__two", "body": {"id": 2}},
    ]
    assert infer_tool_name(samples) is None
    doc = json.loads(
        infer_contract(
            samples,
            claim_type="task_complete",
            source_ref="mcp://runner",
            target_ref="job:deploy",
        )
    )
    assert doc["effect_evidence_required"] is True
    assert doc["required_fields"] == ["id"]
    assert doc["source_ref"] == "mcp://runner"
    assert doc["target_ref"] == "job:deploy"


@pytest.mark.parametrize(
    "bad_sample",
    [
        None,
        "",
        " \n",
        {},
        [],
        {"isError": True, "structuredContent": {"id": 1}},
        {"kind": "mcp", "isError": True, "text": "boom"},
        {"isError": "yes", "structuredContent": {"id": 1}},
        {"isError": None, "structuredContent": {"id": 1}},
        {"kind": "mcp", "is_error": True, "text": '{"id":1}'},
        {"resultType": "input_required", "requestState": "pending"},
        {"resultType": "complete", "result_type": "unknown", "structuredContent": {"id": 1}},
        {"resultType": 1, "structuredContent": {"id": 1}},
        {"kind": "mcp", "output_schema": {"required": ["id"]}, "text": '{"name":"Ada"}'},
        {"outputSchema": {}, "output_schema": {"required": ["id"]}, "text": '{"name":"Ada"}'},
        {"outputSchema": {"required": ["id"]}, "structuredContent": {"name": "Ada"}},
        {"outputSchema": {"required": "id"}, "structuredContent": {"id": 1}},
        {"kind": "mcp", "text": "", "content": [{"type": "text", "text": "secondary"}]},
        {"structuredContent": {"id": 1}, "content": "invalid"},
        {"kind": "mcp", "text": '{"id":1}', "content": [{"type": "text"}]},
        {"content": []},
        {"content": [{"type": "text", "text": "{}"}]},
        {"content": [{"type": "text", "text": "[]"}]},
        {"content": [{"type": "text", "text": ""}]},
        {"structuredContent": {}},
        {"structuredContent": []},
        {"status_code": 404, "body": {"error": "not found"}},
        {"status_code": 500, "body": {"error": "down"}},
        {"status_code": 199, "body": {"id": 1}},
        {"status_code": True, "body": {"id": 1}},
        {"status_code": 200, "body": ""},
        {"status_code": 200, "body": "{}"},
        {"status_code": 200, "body": "{malformed"},
        {"status_code": 200, "body": {"id": 1}, "target_ref": "a", "response_target": "b"},
        {"kind": "json", "body": {}},
        {"kind": "json", "body": "{malformed"},
        {"kind": "stdio", "exit_code": 1, "stdout": '{"ok": true}'},
        {"kind": "stdio", "exit_code": False, "stdout": "ok"},
        {"kind": "stdio", "exit_code": 0, "stdout": ""},
        {"kind": "stdio", "exit_code": 0, "stdout": 42},
        {"kind": "stdio", "exit_code": 0, "output_format": "json", "stdout": "{bad"},
        {"kind": "claim_only", "claim": "all done"},
    ],
)
def test_infer_contract_fail_closed_refusals(bad_sample: object) -> None:
    with pytest.raises(SchemaInvalidError) as exc_info:
        infer_contract([bad_sample], tool_name="mcp__svc__op")
    assert exc_info.value.exit_code == 2


def test_infer_contract_refuses_shipped_empty_http_example() -> None:
    raw = json.loads((EXAMPLES / "http_empty.json").read_text(encoding="utf-8"))
    with pytest.raises(SchemaInvalidError):
        infer_contract([raw])


def test_infer_contract_rejects_empty_sample_list() -> None:
    with pytest.raises(InvalidArgumentError):
        infer_contract([])


def test_infer_contract_propagates_limit_exceeded_on_nested_mcp_json() -> None:
    deeply_nested = "[" * 80 + "1" + "]" * 80
    sample = {"content": [{"type": "text", "text": deeply_nested}], "isError": False}
    with pytest.raises(LimitExceededError) as exc_info:
        infer_contract([sample], tool_name="mcp__svc__op")
    assert exc_info.value.exit_code == 3


# ------------------------------------------------------- path-safe writing --


@pytest.mark.parametrize(
    "valid_name",
    ["mcp__github__get_issue", "get_customer", "tool-1", "fetch.v1"],
)
def test_validate_tool_name_accepts_safe_names(valid_name: str) -> None:
    assert validate_tool_name(valid_name) == valid_name


@pytest.mark.parametrize(
    "bad_name",
    ["", "   ", "a/b", "a\\b", "..", "a..b", "bad\x00name", ".hidden", "./tool", "../escape"],
)
def test_validate_tool_name_rejects_unsafe_names(bad_name: str) -> None:
    with pytest.raises(PathEscapeError) as exc_info:
        validate_tool_name(bad_name)
    assert exc_info.value.exit_code == 3


def test_default_contract_path_resolves_under_contracts_dir(tmp_path: Path) -> None:
    resolved = default_contract_path("mcp__github__get_issue", root=tmp_path)
    expected = (tmp_path / ".resultseal" / "contracts" / "mcp__github__get_issue.json").resolve()
    assert resolved == expected


def test_default_contract_path_blocks_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "project"
    (root / ".resultseal").mkdir(parents=True)
    try:
        (root / ".resultseal" / "contracts").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows requires Developer Mode or permission to create symlinks")
        raise

    with pytest.raises(PathEscapeError) as exc_info:
        default_contract_path("mcp__github__get_issue", root=root)
    assert exc_info.value.exit_code == 3


def test_write_contract_file_refuses_overwrite_without_force(tmp_path: Path) -> None:
    target = default_contract_path("mcp__github__get_issue", root=tmp_path)
    first = render_template("github-issue")
    write_contract_file(target, first)
    assert target.read_text(encoding="utf-8") == first

    with pytest.raises(InvalidArgumentError) as exc_info:
        write_contract_file(target, first)
    assert exc_info.value.exit_code == 2

    second = render_template("github-pr")
    write_contract_file(target, second, force=True)
    assert target.read_text(encoding="utf-8") == second
