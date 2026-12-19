"""The GitHub Pages playground (docs/playground.js) must agree with the engine.

Every shipped fixture and every playground preset is evaluated by both the
JavaScript port (under Node) and ``resultseal.check``; decision, truth state,
and reason codes must be identical. Skipped when Node is not installed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

import resultseal
from resultseal.errors import ResultSealError
from resultseal.limits import Limits
from resultseal.safeio import load_yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
PLAYGROUND = REPO_ROOT / "docs" / "playground.js"
NOW = datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC)
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

_RUNNER = """
const { evaluateObservation, PRESETS } = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
const now = new Date(process.argv[2]);
const results = cases.map(([raw, contract]) => evaluateObservation(raw, contract, now));
process.stdout.write(JSON.stringify({ results, presets: PRESETS }));
"""


def _run_node(cases: list[tuple[object, object]]) -> dict[str, object]:
    assert NODE is not None
    completed = subprocess.run(
        [NODE, "-e", _RUNNER, str(PLAYGROUND), NOW.isoformat()],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        check=True,
    )
    output: dict[str, object] = json.loads(completed.stdout)
    return output


def _python_verdict(raw: dict[str, object], contract: dict[str, object]) -> dict[str, object]:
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


def _fixture_cases() -> list[tuple[str, dict[str, object], dict[str, object]]]:
    cases = []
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


EDGE_CASES: list[tuple[str, dict[str, object], dict[str, object]]] = [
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


def test_playground_matches_engine_on_fixtures_and_edge_cases() -> None:
    cases = _fixture_cases() + EDGE_CASES
    output = _run_node([(raw, contract) for _, raw, contract in cases])
    results = output["results"]
    assert isinstance(results, list)
    for (name, raw, contract), js_result in zip(cases, results, strict=True):
        assert _js_verdict(js_result) == _python_verdict(raw, contract), name


def test_playground_presets_match_engine_and_their_labels() -> None:
    presets = _run_node([])["presets"]
    assert isinstance(presets, dict) and presets
    assert "stripe_empty_list" in presets
    cases = [(p["raw"], p["contract"]) for p in presets.values()]
    results = _run_node(cases)["results"]
    assert isinstance(results, list)
    for (key, preset), js_result in zip(presets.items(), results, strict=True):
        engine = _python_verdict(preset["raw"], preset["contract"])
        assert _js_verdict(js_result) == engine, key
        assert engine.get("decision") == preset["expect"], key


def test_pages_static_seo_and_assets_are_in_sync() -> None:
    docs = REPO_ROOT / "docs"
    for name in (".nojekyll", "sitemap.xml", "llms.txt", "logo-80.png", "logo-112.png"):
        assert (docs / name).is_file(), name
    assert (docs / "logo-80.png").stat().st_size < 20_000
    assert (docs / "logo-112.png").stat().st_size < 20_000

    html = (docs / "index.html").read_text(encoding="utf-8")
    assert "logo-80.png" in html
    assert "logo-112.png" in html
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
    assert any(
        isinstance(node, dict) and node.get("@type") == "SoftwareSourceCode"
        for node in ld_data.get("@graph", [])
    )

    for fixture in sorted((REPO_ROOT / "fixtures").glob("*.yaml")):
        assert fixture.name in html, f"{fixture.name} missing from docs/index.html"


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
        "Stale — click Evaluate",
        "isVerdictStale",
        'addEventListener("input"',
    ):
        assert token in html, f"{token!r} missing from docs/index.html"
    for token in (".verdict-box.stale", ".verdict-stale"):
        assert token in css, f"{token!r} missing from docs/styles.css"
