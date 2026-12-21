"""The GitHub Pages playground (docs/playground.js) must agree with the engine.

Node tests compare JSON-compatible fixtures and every preset with Python.
Static checks also run when Node is unavailable.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import pytest

import resultseal
from resultseal.errors import ResultSealError
from resultseal.limits import Limits
from resultseal.rules import _DECIMAL_ZEROS
from resultseal.safeio import load_yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
PLAYGROUND = REPO_ROOT / "docs" / "playground.js"
NOW = datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC)
NODE = shutil.which("node")
Document = Mapping[str, object]

requires_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

_RUNNER = """
const { evaluateObservation, PRESETS } = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
const now = new Date(process.argv[2]);
const results = cases.map(([raw, contract]) => evaluateObservation(raw, contract, now));
process.stdout.write(JSON.stringify({ results, presets: PRESETS }));
"""


def _run_node(cases: list[tuple[Document, Document]]) -> dict[str, object]:
    assert NODE is not None
    completed = subprocess.run(
        [NODE, "-e", _RUNNER, str(PLAYGROUND), NOW.isoformat()],
        input=json.dumps(cases),
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    output: dict[str, object] = json.loads(completed.stdout)
    return output


def _python_verdict(raw: Document, contract: Document) -> dict[str, object]:
    try:
        result = resultseal.check(raw, resultseal.load_contract(contract), now=NOW)
    except ResultSealError as exc:
        return {"error": exc.code}
    return {
        "decision": result.decision.value,
        "truth_state": result.truth_state.value,
        "reason_codes": list(result.reason_codes),
    }


def _js_verdict(result: dict[str, object]) -> dict[str, object]:
    return {"error": result["error"]} if "error" in result else result


def _assert_parity(cases: list[tuple[Document, Document]]) -> None:
    results = _run_node(cases)["results"]
    assert isinstance(results, list)
    for (raw, contract), result in zip(cases, results, strict=True):
        assert _js_verdict(result) == _python_verdict(raw, contract), (raw, contract)


def _fixture_cases() -> list[tuple[str, Document, Document]]:
    cases: list[tuple[str, Document, Document]] = []
    for path in sorted((REPO_ROOT / "fixtures").glob("*.yaml")):
        doc = load_yaml(path.read_bytes(), Limits())
        assert isinstance(doc, dict)
        contract, raw = doc.get("contract"), doc["input"]
        assert isinstance(raw, dict)
        if contract is None or raw.get("kind") == "yaml":
            continue  # nested-YAML inputs are CLI-only in the playground
        assert isinstance(contract, dict)
        cases.append((path.name, raw, contract))
    return cases


EDGE_CASES: list[tuple[str, Document, Document]] = [
    (
        "missing-required-fields-key",
        {"kind": "json", "source_ref": "s", "target_ref": "t", "body": {"a": 1}},
        {"schema_version": "1", "claim_type": "found",
         "freshness": {"mode": "not_required"}, "source_ref": "s", "target_ref": "t"},
    ),
    (
        "naive-timestamp-under-max-age",
        {"kind": "json", "source_ref": "s", "target_ref": "t", "body": {"a": 1},
         "observed_at": "2026-08-21T11:59:30"},
        {"schema_version": "1", "claim_type": "found", "required_fields": ["a"],
         "freshness": {"mode": "max_age_seconds", "max_age_seconds": 60},
         "source_ref": "s", "target_ref": "t"},
    ),
    (
        "fresh-timestamp-under-max-age",
        {"kind": "json", "source_ref": "s", "target_ref": "t", "body": {"a": 1},
         "observed_at": "2026-08-21T11:59:30Z"},
        {"schema_version": "1", "claim_type": "found", "required_fields": ["a"],
         "freshness": {"mode": "max_age_seconds", "max_age_seconds": 60},
         "source_ref": "s", "target_ref": "t"},
    ),
    (
        "stdio-nonzero-exit",
        {"exit_code": 2, "stdout": "{}", "source_ref": "s", "target_ref": "t"},
        {"schema_version": "1", "claim_type": "found", "required_fields": [],
         "freshness": {"mode": "not_required"}, "source_ref": "s", "target_ref": "t"},
    ),
    (
        "effect-without-evidence",
        {"kind": "json", "source_ref": "s", "target_ref": "t", "body": {"status": 204}},
        {"schema_version": "1", "claim_type": "effect_observed", "required_fields": ["status"],
         "freshness": {"mode": "not_required"}, "source_ref": "s", "target_ref": "t",
         "effect_evidence_required": True},
    ),
]

BOUNDARY_CONTRACT = {
    "schema_version": "1", "claim_type": "found", "required_fields": [],
    "freshness": {"mode": "not_required"}, "source_ref": "s", "target_ref": "t",
}
EDGE_CASES.extend([
    ("null-observed-at", {"body": {"id": 1}, "observed_at": None,
                          "source_ref": "s", "target_ref": "t"}, BOUNDARY_CONTRACT),
    ("mcp-missing-schema-field", {"kind": "mcp", "structuredContent": {"id": 1},
                                  "outputSchema": {"required": ["id", "name"]},
                                  "source_ref": "s", "target_ref": "t"}, BOUNDARY_CONTRACT),
    ("mcp-schema-needs-object", {"kind": "mcp", "text": "answer",
                                "outputSchema": {"required": ["id"]},
                                "source_ref": "s", "target_ref": "t"}, BOUNDARY_CONTRACT),
    ("mcp-content-text", {"kind": "mcp", "content": [{"type": "text", "text": "Ada"},
                                                     {"type": "image", "data": "aGk="},
                                                     {"type": "text", "text": "Lovelace"}],
                          "isError": False, "source_ref": "s", "target_ref": "t"},
     BOUNDARY_CONTRACT),
    ("mcp-content-empty", {"kind": "mcp", "content": [], "isError": False,
                           "source_ref": "s", "target_ref": "t"}, BOUNDARY_CONTRACT),
    ("mcp-text-over-content", {"kind": "mcp", "text": "",
                               "content": [{"type": "text", "text": "Ada"}],
                               "source_ref": "s", "target_ref": "t"}, BOUNDARY_CONTRACT),
    ("nested-depth", {"body": "[" * 40 + "1" + "]" * 40,
                       "source_ref": "s", "target_ref": "t"}, BOUNDARY_CONTRACT),
    ("nested-nodes", {"body": "[" + "0," * 4096 + "0]",
                       "source_ref": "s", "target_ref": "t"}, BOUNDARY_CONTRACT),
    ("nested-infinity", {"body": "1e999", "source_ref": "s", "target_ref": "t"},
     BOUNDARY_CONTRACT),
    ("lone-surrogate", {"body": {"name": "\ud800"}, "source_ref": "s", "target_ref": "t"},
     BOUNDARY_CONTRACT),
    ("lone-surrogate-key", {"body": {"\udfff": 1}, "source_ref": "s", "target_ref": "t"},
     BOUNDARY_CONTRACT),
    ("nested-surrogate", {"body": '{"name":"\\ud800"}', "source_ref": "s", "target_ref": "t"},
     BOUNDARY_CONTRACT),
    ("supplementary-unicode", {"body": {"name": "😀"}, "source_ref": "s", "target_ref": "t"},
     BOUNDARY_CONTRACT),
])


@requires_node
def test_playground_matches_engine_on_fixtures_and_edge_cases() -> None:
    cases = _fixture_cases() + EDGE_CASES
    output = _run_node([(raw, contract) for _, raw, contract in cases])
    results = output["results"]
    assert isinstance(results, list)
    for (name, raw, contract), js_result in zip(cases, results, strict=True):
        assert _js_verdict(js_result) == _python_verdict(raw, contract), name


@requires_node
def test_playground_validates_evidence_and_limits_like_python() -> None:
    identity = {"source_ref": "s", "target_ref": "t"}
    mcp = {**identity, "kind": "mcp", "structuredContent": {"id": 1}}
    raw = {**identity, "body": {"id": 1}}
    cases: list[tuple[Document, Document]] = [
        ({**mcp, "isError": "false"}, BOUNDARY_CONTRACT),
        ({**mcp, "isError": None}, BOUNDARY_CONTRACT),
        ({**mcp, "outputSchema": None}, BOUNDARY_CONTRACT),
        ({**mcp, "outputSchema": {"required": "name"}}, BOUNDARY_CONTRACT),
        ({**mcp, "outputSchema": {"required": [1]}}, BOUNDARY_CONTRACT),
        ({**mcp, "outputSchema": {"required": [""]}}, BOUNDARY_CONTRACT),
        ({**identity, "kind": "mcp", "text": "\n\t"}, BOUNDARY_CONTRACT),
        ({**identity, "kind": "mcp", "text": "\u0085"}, BOUNDARY_CONTRACT),
        ({**raw, "evidence_refs": ["\x1c"]}, BOUNDARY_CONTRACT),
        ({**raw, "status_code": 200, "response_target": "other"}, BOUNDARY_CONTRACT),
        ({**raw, "evidence_refs": [" "]}, BOUNDARY_CONTRACT),
        ({**raw, "evidence_refs": ["x"] * 65}, BOUNDARY_CONTRACT),
        ({**raw, "observed_at": "a" * 65}, BOUNDARY_CONTRACT),
        ({**raw, "observation_id": "x" * 257}, BOUNDARY_CONTRACT),
        ({**raw, "metadata": {str(i): i for i in range(64)}}, BOUNDARY_CONTRACT),
        ({**raw, "body": '{"id":1,"id":2}'}, BOUNDARY_CONTRACT),
        (raw, {**BOUNDARY_CONTRACT, "effect_evidence_required": None}),
        (raw, {**BOUNDARY_CONTRACT, "target_ref": "x" * 1025}),
        (raw, {**BOUNDARY_CONTRACT, "not_found_sentinel": "x" * 257}),
        (raw, {**BOUNDARY_CONTRACT, "required_fields": ["😀" * 256]}),
    ]
    _assert_parity(cases)


@requires_node
def test_playground_checks_unverified_completion_like_python() -> None:
    pending = {"source_ref": "s", "target_ref": "t", "body": {"status": "pending"}}
    done = {**pending, "body": {"status": "done"}, "evidence_refs": ["readback:42"]}
    cases: list[tuple[Document, Document]] = []
    for claim in ("task_complete", "effect_observed"):
        contract = {**BOUNDARY_CONTRACT, "required_fields": ["status"], "claim_type": claim}
        cases.extend([
            (pending, contract),
            (done, contract),
            (done, {**contract, "effect_evidence_required": False}),
        ])
    _assert_parity(cases)


@requires_node
def test_playground_compares_unicode_versions_like_python() -> None:
    versions = [
        ("revision-٩", "revision-12"),
        ("revision-١2", "revision-12"),
        ("revision-9", "revision-１２"),
        ("revision-𝟙𝟚", "revision-١١"),
        ("rev\U00011f59", "rev10"),
        ("rev\U00010d49", "rev10"),
        ("rev\U00011de9", "rev10"),
        ("rev\U000116da0\U0001e5fa", "rev9"),
        ("A", "٩"),
        ("release-𐀀", "release-\ue000"),
        ("release-2b", "release-02a"),
    ]
    # Exercise each pinned decimal set in both directions so a missing
    # browser mapping cannot turn a numeric tie into a lexical difference.
    for zero in _DECIMAL_ZEROS:
        version = "v" + "".join(chr(zero + digit) for digit in range(10))
        versions.extend([(version, "v123456789"), ("v123456789", version)])
    cases: list[tuple[Document, Document]] = [
        (
            {"source_ref": "s", "target_ref": "t", "body": 1, "source_version": observed},
            {**BOUNDARY_CONTRACT, "freshness": {"mode": "source_version"},
             "min_source_version": minimum},
        )
        for observed, minimum in versions
    ]
    _assert_parity(cases)


@requires_node
def test_playground_mcp_text_matches_the_python_adapter() -> None:
    identity = {"source_ref": "s", "target_ref": "t"}
    mcp = {**identity, "kind": "mcp"}
    record = {"type": "text", "text": '{"id":42}'}
    required = {**BOUNDARY_CONTRACT, "required_fields": ["id"]}
    cases: list[tuple[Document, Document]] = [
        ({**identity, "content": [record]}, required),
        ({**mcp, "content": [record], "outputSchema": {"required": ["id"]}}, required),
        ({**mcp, "text": "  []"}, BOUNDARY_CONTRACT),
        ({**mcp, "text": "\u0085[]"}, BOUNDARY_CONTRACT),
        ({**mcp, "text": "  {}"}, BOUNDARY_CONTRACT),
        ({**mcp, "text": '{"id":42,"id":7}'}, BOUNDARY_CONTRACT),
        ({**mcp, "text": "[invalid"}, BOUNDARY_CONTRACT),
        ({**mcp, "text": "[invalid", "isError": True}, required),
        ({**mcp, "text": "[invalid", "structuredContent": {"id": 42}}, required),
        ({**mcp, "text": "[" * 33 + "0" + "]" * 33}, BOUNDARY_CONTRACT),
        ({**mcp, "is_error": True, "content": [record]}, required),
        ({**mcp, "structured_content": {"id": 42}}, required),
        ({**mcp, "output_schema": {}, "outputSchema": {}}, required),
        ({**mcp, "text": 3, "content": [record]}, required),
        ({**identity, "status_code": 500, "content": [record]}, required),
    ]
    _assert_parity(cases)


@requires_node
def test_playground_cannot_seal_a_nonfinal_mcp_result() -> None:
    mcp = {"source_ref": "s", "target_ref": "t"}
    content = [{"type": "text", "text": '{"id": "42"}'}]
    cases: list[tuple[Document, Document]] = [
        ({**mcp, "resultType": "input_required", "requestState": "waiting"}, BOUNDARY_CONTRACT),
        ({**mcp, "result_type": "task", "content": content}, BOUNDARY_CONTRACT),
        (
            {**mcp, "resultType": "complete", "result_type": "unknown", "structuredContent": 42},
            BOUNDARY_CONTRACT,
        ),
        ({**mcp, "resultType": None, "content": content}, BOUNDARY_CONTRACT),
        ({**mcp, "resultType": "complete", "content": content}, BOUNDARY_CONTRACT),
    ]
    results = _run_node(cases)["results"]
    assert isinstance(results, list)
    for result in results[:3]:
        assert result["decision"] == "blocked" and result["reason_codes"] == ["PROTOCOL_CONFLICT"]
    assert results[3]["error"] == "SCHEMA_INVALID"
    assert results[4]["decision"] == "sealed"
    _assert_parity(cases)


@requires_node
def test_playground_rejects_malformed_mcp_blocks_before_selecting_payload() -> None:
    mcp = {"kind": "mcp", "source_ref": "s", "target_ref": "t"}
    valid = {"type": "text", "text": '{"id":"42"}'}
    invalid: list[object] = [
        None, "text", {}, [None], ["text"], [{}], [{"type": 1}], [{"type": " "}],
        [{"type": "text"}], [{"type": "text", "text": None}, valid],
    ]
    cases: list[tuple[Document, Document]] = [
        ({**mcp, "content": content, **preferred}, BOUNDARY_CONTRACT)
        for content in invalid
        for preferred in ({}, {"text": "ok"}, {"structuredContent": {"id": "42"}})
    ]
    results = _run_node(cases)["results"]
    assert isinstance(results, list)
    for result, (raw, contract) in zip(results, cases, strict=True):
        assert _js_verdict(result) == {"error": "SCHEMA_INVALID"}, raw
        assert _js_verdict(result) == _python_verdict(raw, contract), raw


@requires_node
def test_playground_matches_literal_field_checks() -> None:
    contract = {
        **BOUNDARY_CONTRACT,
        "non_empty_fields": ["items"],
        "required_values": {"has_more": False, "phase": "done"},
    }
    body = {"items": [1], "has_more": False, "phase": "done"}
    raw = {"source_ref": "s", "target_ref": "t", "body": body}
    cases: list[tuple[Document, Document]] = [
        (raw, contract),
        ({**raw, "body": {"items": []}}, contract),
        ({**raw, "body": {**body, "phase": " done"}}, contract),
        ({**raw, "body": {**body, "items": [], "has_more": True}}, contract),
        (
            {**raw, "body": {"__proto__": "ok"}},
            {**BOUNDARY_CONTRACT, "required_values": {"__proto__": "ok"}},
        ),
        (raw, {**contract, "non_empty_fields": ["items"] * 65}),
        (raw, {**contract, "non_empty_fields": None}),
        (raw, {**contract, "non_empty_fields": [""]}),
        (raw, {**contract, "required_values": {str(i): True for i in range(65)}}),
        (raw, {**contract, "required_values": None}),
        (raw, {**contract, "required_values": []}),
    ]
    value: object
    for value in (None, [], {}, "", " \n", "\u0085", False, 0):
        cases.append(({**raw, "body": {**body, "items": value}}, contract))
    for value in (True, 0, 1, None, "false"):
        cases.append(({**raw, "body": {**body, "has_more": value}}, contract))
    for value in (None, [], {}, "", " \n", "\u0085", "x" * 257, 0, 1):
        cases.append((raw, {**contract, "required_values": {"phase": value}}))
    _assert_parity(cases)


@requires_node
def test_playground_matches_clock_precision_and_offsets() -> None:
    contract = {
        **BOUNDARY_CONTRACT,
        "freshness": {"mode": "max_age_seconds", "max_age_seconds": 0},
    }
    raw = {"source_ref": "s", "target_ref": "t", "body": {"id": 1}}
    stamps = [
        "2026-08-21T13:15:00+00:75\x00",
        "2026-08-21T12:00:00-00:00:00.5",
        "2026-08-21T12:00:00.0000009Z",
        "2026-08-21T12:00:00,000001Z",
        "2026-08-21T12:00:00.000000000Z",
        "2026-08-21T15:00:00+03",
        "2026-08-21 15:07:01+03:07:01",
        "20260821T150701+030701",
        "2026-08-21T12:00:00+24:00",
        "2026-08-21T12:00:00+00:60",
        "2026-08-20T24:00:00-12:00",
        "2026-08-21T00:00:00-12:00",
        "20260820T240000-1200",
    ]
    _assert_parity([({**raw, "observed_at": stamp}, contract) for stamp in stamps])


@requires_node
def test_editor_distinguishes_decimal_notation_from_integer_fields() -> None:
    assert NODE is not None
    script = r"""
    const assert = require("node:assert/strict");
    const { parseDocument, evaluateObservation, PRESETS } = require(process.argv[1]);
    const { raw, contract } = PRESETS.valid_mcp;
    const identity = {source_ref: raw.source_ref, target_ref: raw.target_ref};
    const check = (doc, spec = contract) => evaluateObservation({...identity, ...doc}, spec);
    for (const code of ["200.0", "2e2", "2.00E+2", "200.00000000000001"]) {
      const input = JSON.stringify({kind:"http_json", ...identity,
        body:raw.structuredContent, status_code:"CODE"}).replace('"CODE"', code);
      const http = parseDocument(input);
      assert.equal(evaluateObservation(http, contract).error, "SCHEMA_INVALID", input);
    }
    const stdio = parseDocument('{"exit\\u005fcode":0.0,"stdout":"valid"}');
    assert.equal(evaluateObservation(stdio, contract).error, "SCHEMA_INVALID");
    const freshness = parseDocument(
      '{"freshness":{"max_age_seconds":60.0,"mode":"max_age_seconds"}}'
    );
    assert.equal(check(raw, {...contract, ...freshness}).error, "CONTRACT_INVALID");
    const body = parseDocument('{"status_code":200.0,"name":"Ada","customer_id":"42"}');
    assert.equal(check({kind:"http_json", status_code:200, body}).decision, "sealed");
    """
    subprocess.run([NODE, "-e", script, str(PLAYGROUND)], check=True)


@requires_node
def test_playground_editor_handles_ambiguous_json_and_timestamp_boundaries() -> None:
    assert NODE is not None
    script = r"""
    const assert = require("node:assert/strict");
    const { parseDocument, evaluateObservation, PRESETS } = require(process.argv[1]);
    assert.throws(() => parseDocument('{"ok":true,"\\u006fk":false}'), /Duplicate key/);
    assert.deepEqual(parseDocument('[{"a":"{}:"},{"a":2}]'), [{a:"{}:"}, {a:2}]);
    assert.throws(() => parseDocument(JSON.stringify("é".repeat(65536))), /128 KiB/);
    const { raw, contract } = PRESETS.valid_mcp;
    const freshness = { mode: "max_age_seconds", max_age_seconds: 0 };
    const now = new Date("2026-03-02T00:00:00.100Z");
    const check = (input) => evaluateObservation(input, {...contract, freshness}, now);
    assert.equal(check(raw).decision, "sealed");
    for (const observed_at of ["2026-03-02T00:00:00.100001Z", "2026-03-02T00:00:00.099999Z"]) {
      assert.deepEqual(check({...raw, observed_at}).reason_codes, ["STALE_OBSERVATION"]);
    }
    for (const observed_at of ["2026-02-30T00:00:00.100Z", "2026-03-01T24:00:00Z"]) {
      assert.deepEqual(check({...raw, observed_at}).reason_codes, ["SCHEMA_INVALID"]);
    }
    """
    subprocess.run([NODE, "-e", script, str(PLAYGROUND)], check=True)


@requires_node
def test_playground_presets_match_engine_and_their_labels() -> None:
    presets = _run_node([])["presets"]
    assert isinstance(presets, dict) and presets
    assert {"stripe_empty_list", "orders_first_page", "task_running", "mcp_text"} <= presets.keys()
    for path in ("README.md", "docs/index.html", "docs/llms.txt"):
        text = (REPO_ROOT / path).read_text(encoding="utf-8")
        assert set(re.findall(r'\?preset=([\w-]+)', text)) <= presets.keys(), path
    cases = [(p["raw"], p["contract"]) for p in presets.values()]
    results = _run_node(cases)["results"]
    assert isinstance(results, list)
    for (key, preset), js_result in zip(presets.items(), results, strict=True):
        engine = _python_verdict(preset["raw"], preset["contract"])
        assert _js_verdict(js_result) == engine, key
        assert engine.get("decision") == preset["expect"], key


@requires_node
def test_slack_walkthrough_reproduces_the_blocked_preset() -> None:
    presets = _run_node([])["presets"]
    assert isinstance(presets, dict)
    slack = presets["slack_ok_false"]
    page = (REPO_ROOT / "docs/index.html").read_text(encoding="utf-8")
    example = page.split('aria-labelledby="label-slack"><code>', 1)[1].split("</code>", 1)[0]
    raw, _ = json.JSONDecoder().raw_decode(example[example.index("{"):])
    assert raw == slack["raw"]
    assert _python_verdict(raw, slack["contract"])["reason_codes"] == ["MISSING_REQUIRED_FIELD"]


@requires_node
def test_shipping_examples_differ_only_in_source_version() -> None:
    presets = _run_node([])["presets"]
    assert isinstance(presets, dict)
    stale, fresh = presets["stale_revision"], presets["fresh_revision"]
    for kind, preset in (("stale", stale), ("fresh", fresh)):
        path = REPO_ROOT / "fixtures" / f"shipping-{kind}.yaml"
        fixture = load_yaml(path.read_bytes(), Limits())
        assert isinstance(fixture, dict)
        assert preset["contract"] == fixture["contract"]
        assert preset["raw"] == fixture["input"]
    assert stale["contract"] == fresh["contract"]
    assert stale["raw"]["source_version"] == "revision-9"
    assert fresh["raw"] == {**stale["raw"], "source_version": "revision-12"}
    assert _python_verdict(stale["raw"], stale["contract"])["reason_codes"] == [
        "STALE_OBSERVATION"
    ]
    assert _python_verdict(fresh["raw"], fresh["contract"])["decision"] == "sealed"


def test_pages_static_seo_and_assets_are_in_sync() -> None:
    docs = REPO_ROOT / "docs"
    for name in (
        ".nojekyll",
        "sitemap.xml",
        "llms.txt",
        "logo.png",
        "favicon.png",
        "social-preview.png",
    ):
        assert (docs / name).is_file(), name

    html = (docs / "index.html").read_text(encoding="utf-8")
    assert html.index('id="verdictBox"') < html.index('id="rawInput"')
    assert 'src="logo.png"' in html
    assert 'href="favicon.png"' in html
    assert "social-preview.png" in html
    assert "URLSearchParams" in html
    assert 'href="?preset=stripe_empty_list"' in html
    assert 'data-preset="stripe_empty_list"' in html

    ld_match = re.search(
        r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
        html,
        flags=re.DOTALL,
    )
    assert ld_match is not None
    ld_data = json.loads(ld_match.group(1))
    [source] = [
        node
        for node in ld_data.get("@graph", [])
        if isinstance(node, dict) and node.get("@type") == "SoftwareSourceCode"
    ]
    assert source["version"] == resultseal.__version__
    for asset in ("styles.css", "playground.js"):
        assert f'"{asset}?v={resultseal.__version__}"' in html


def test_fixture_catalog_and_page_counts_match_the_replay_suite() -> None:
    docs = REPO_ROOT / "docs"
    html = (docs / "index.html").read_text(encoding="utf-8")
    catalog = (docs / "specs" / "FIXTURE_CATALOG.md").read_text(encoding="utf-8")
    expected = {}
    for path in sorted((REPO_ROOT / "fixtures").glob("*.yaml")):
        fixture = load_yaml(path.read_bytes(), Limits())
        assert isinstance(fixture, dict) and isinstance(fixture["expected"], dict)
        decision = fixture["expected"]["decision"]
        assert isinstance(decision, str)
        expected[path.name] = decision
        assert catalog.count(f"`{path.name}`") == 1

    rows = re.findall(r'<tr data-outcome="(\w+)">\s*<td [^>]*><code>([^<]+)</code>', html)
    assert sorted(rows) == sorted((outcome, name) for name, outcome in expected.items())
    for outcome, count in Counter(expected.values()).items():
        assert f"{outcome.title()} ({count})" in html
    total = len(expected)
    assert f"All ({total})" in html
    assert f"Showing {total} of {total} fixtures" in html
    assert f"Fixtures ({total})" in html


def test_playground_explains_each_decision_reason() -> None:
    docs = REPO_ROOT / "docs"
    html = (docs / "index.html").read_text(encoding="utf-8")
    rules = (docs / "specs" / "PROMOTION_RULES.md").read_text(encoding="utf-8")
    codes = set(re.findall(r"`([A-Z]+(?:_[A-Z]+)+)`", rules))
    displayed = re.findall(r'<dt class="reason-code">(\w+)</dt>', html)
    assert sorted(displayed) == sorted(codes)
    assert f"Reason Codes ({len(codes)})" in html
    assert f"Decision reason codes ({len(codes)})" in html


@requires_node
def test_playground_stale_verdict_helper() -> None:
    assert NODE is not None
    script = """
    const assert = require("assert");
    const { isVerdictStale } = require(process.argv[1]);
    const initial = { raw: '{"a":1}', contract: '{"b":2}' };
    assert.strictEqual(isVerdictStale(null, '{"a":1}', '{"b":2}'), false);
    assert.strictEqual(isVerdictStale(initial, '{"a":1}', '{"b":2}'), false);
    assert.strictEqual(isVerdictStale(initial, '{"a":2}', '{"b":2}'), true);
    assert.strictEqual(isVerdictStale(initial, '{"a":1}', '{"b":3}'), true);
    assert.strictEqual(isVerdictStale(initial, '{"a":1}', '{"b":2}'), false);
    const reevaluated = { raw: '{"a":2}', contract: '{"b":3}' };
    assert.strictEqual(isVerdictStale(reevaluated, '{"a":2}', '{"b":3}'), false);
    """
    subprocess.run([NODE, "-e", script, str(PLAYGROUND)], check=True)


def test_playground_stale_verdict_wiring() -> None:
    docs = REPO_ROOT / "docs"
    html = (docs / "index.html").read_text(encoding="utf-8")
    css = (docs / "styles.css").read_text(encoding="utf-8")
    for token in (
        'id="verdictStale"',
        "Inputs changed. Evaluate the contract again.",
        "isVerdictStale",
        'addEventListener("input"',
    ):
        assert token in html, f"{token!r} missing from docs/index.html"
    for token in (".verdict-box.stale", ".verdict-stale"):
        assert token in css, f"{token!r} missing from docs/styles.css"
