"""The Claude Code / Codex plugin under plugins/resultseal.

The hook is driven the way both hosts drive it: one PostToolUse event as JSON
on stdin, a block decision as JSON on stdout, exit code 0 either way.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from resultseal.canonical import decision_fingerprint
from resultseal.limits import Limits

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN = REPO_ROOT / "plugins" / "resultseal"
HOOK = PLUGIN / "scripts" / "resultseal_hook.py"
TOOL = "mcp__crm__get_customer"

CONTRACT = {
    "schema_version": "1",
    "claim_type": "found",
    "required_fields": ["customer_id", "name"],
    "freshness": {"mode": "not_required"},
    "source_ref": "mcp://crm",
    "target_ref": "crm:customer",
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    contracts = tmp_path / ".resultseal" / "contracts"
    contracts.mkdir(parents=True)
    (contracts / f"{TOOL}.json").write_text(json.dumps(CONTRACT), encoding="utf-8")
    return tmp_path


def run_hook_raw(
    project: Path, tool_response: object, tool_name: str = TOOL
) -> subprocess.CompletedProcess[str]:
    event = {
        "hook_event_name": "PostToolUse",
        "cwd": str(project),
        "tool_name": tool_name,
        "tool_input": {"customer_id": "42"},
        "tool_response": tool_response,
        "tool_use_id": "toolu_01",
    }
    env = {"PATH": "", "CLAUDE_PROJECT_DIR": str(project)}
    if (REPO_ROOT / "src").is_dir():
        env["PYTHONPATH"] = str(REPO_ROOT / "src")
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def run_hook(project: Path, tool_response: object, tool_name: str = TOOL) -> dict[str, object]:
    completed = run_hook_raw(project, tool_response, tool_name)
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout) if completed.stdout.strip() else {}


def text_blocks(value: object) -> list[dict[str, str]]:
    return [{"type": "text", "text": json.dumps(value)}]


def test_empty_claude_result_is_blocked(project: Path) -> None:
    output = run_hook(project, text_blocks([]))
    assert output["decision"] == "block"
    assert "EMPTY_WITHOUT_NOT_FOUND_SENTINEL" in str(output["reason"])


def test_complete_json_text_passes_silently(project: Path) -> None:
    assert run_hook(project, text_blocks({"customer_id": "42", "name": "Ada"})) == {}


def test_codex_structured_content_missing_field_is_blocked(project: Path) -> None:
    response = {"content": [], "structuredContent": {"customer_id": "42"}, "isError": False}
    output = run_hook(project, response)
    assert "MISSING_REQUIRED_FIELD" in str(output["reason"])


def test_codex_structured_content_complete_passes(project: Path) -> None:
    response = {
        "content": [{"type": "text", "text": "Ada"}],
        "structuredContent": {"customer_id": "42", "name": "Ada"},
        "isError": False,
    }
    assert run_hook(project, response) == {}


def test_is_error_result_is_blocked(project: Path) -> None:
    response = {"content": [{"type": "text", "text": "upstream timeout"}], "isError": True}
    output = run_hook(project, response)
    assert "PROTOCOL_CONFLICT" in str(output["reason"])


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"text": ""}, "EMPTY_WITHOUT_NOT_FOUND_SENTINEL"),
        ({"outputSchema": {"required": ["email"]}}, "MISSING_REQUIRED_FIELD"),
        ({"isError": "true"}, "SCHEMA_INVALID"),
        ({"source_ref": "mcp://other"}, "SOURCE_MISMATCH"),
        ({"text": '{"customer_id":'}, "PARSE_FAILED"),
    ],
)
def test_hook_preserves_mcp_checks(
    project: Path, fields: dict[str, object], reason: str
) -> None:
    response = {"content": text_blocks({"customer_id": "42", "name": "Ada"}), **fields}
    completed = run_hook_raw(project, response)
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["decision"] == "block"
    assert _parse_single_stderr_event(completed.stderr)["error_code"] == reason


def test_hook_checks_flat_text_without_content_blocks(project: Path) -> None:
    response = {"text": '{"customer_id":"42","name":"Ada"}'}
    assert run_hook(project, response) == {}


def test_plain_text_result_cannot_satisfy_required_fields(project: Path) -> None:
    output = run_hook(project, "No customer found")
    assert "MISSING_REQUIRED_FIELD" in str(output["reason"])


def test_json_text_over_one_string_limit_is_checked_as_a_document(project: Path) -> None:
    rows = [{"customer_id": str(i), "name": "Ada Lovelace " * 20} for i in range(80)]
    record = {"customer_id": "42", "name": "Ada", "history": rows}
    assert len(json.dumps(record)) > 16_384
    assert run_hook(project, text_blocks(record)) == {}


def test_not_found_sentinel_seals_absence(project: Path) -> None:
    contract = {**CONTRACT, "claim_type": "not_found", "required_fields": [],
                "not_found_sentinel": "NOT_FOUND"}
    path = project / ".resultseal" / "contracts" / "mcp__crm__find_customer.yaml"
    path.write_text(json.dumps(contract), encoding="utf-8")
    sealed = run_hook(project, text_blocks({"status": "NOT_FOUND"}), "mcp__crm__find_customer")
    assert sealed == {}
    blocked = run_hook(project, text_blocks([]), "mcp__crm__find_customer")
    assert "EMPTY_WITHOUT_NOT_FOUND_SENTINEL" in str(blocked["reason"])


@pytest.mark.parametrize("suffix", [".json", ".yaml"])
def test_contract_without_refs_is_labelled_with_the_tool_name(project: Path, suffix: str) -> None:
    contract = {k: v for k, v in CONTRACT.items() if k not in ("source_ref", "target_ref")}
    contracts = project / ".resultseal" / "contracts"
    (contracts / f"{TOOL}.json").unlink()
    (contracts / f"{TOOL}{suffix}").write_text(json.dumps(contract), encoding="utf-8")
    blocked = run_hook(project, [])
    assert "EMPTY_WITHOUT_NOT_FOUND_SENTINEL" in str(blocked["reason"])
    assert run_hook(project, text_blocks({"customer_id": "42", "name": "Ada"})) == {}


def run_hook_without_resultseal(project: Path, bin_dir: Path) -> subprocess.CompletedProcess[str]:
    event = {"hook_event_name": "PostToolUse", "cwd": str(project), "tool_name": TOOL,
             "tool_response": []}
    return subprocess.run(
        [sys.executable, "-S", str(HOOK)],
        input=json.dumps(event), capture_output=True, text=True, check=False,
        env={"PATH": str(bin_dir), "CLAUDE_PROJECT_DIR": str(project)},
    )


def test_missing_package_is_fetched_with_uv(project: Path, tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "uv-calls"
    uv = bin_dir / "uv"
    uv.write_text(
        f'#!/bin/sh\necho "$@" >> {calls}\necho "$RESULTSEAL_HOOK_DELEGATED" >> {calls}\n'
        'echo \'{"decision": "block", "reason": "from uv"}\'\n',
        encoding="utf-8",
    )
    uv.chmod(0o755)
    completed = run_hook_without_resultseal(project, bin_dir)
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["reason"] == "from uv"
    args, delegated = calls.read_text(encoding="utf-8").splitlines()
    assert args.startswith("run --quiet --no-project --with resultseal>=0.4,<1 python ")
    assert args.endswith(str(HOOK))
    assert delegated == "1"


@pytest.fixture
def failing_uv_bin(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    uv.write_text(
        "#!/bin/sh\necho 'error: Failed to fetch resultseal' >&2\nexit 2\n",
        encoding="utf-8",
    )
    uv.chmod(0o755)
    return bin_dir


def test_failed_uv_fetch_blocks_instead_of_passing(project: Path, failing_uv_bin: Path) -> None:
    completed = run_hook_without_resultseal(project, failing_uv_bin)
    assert completed.returncode == 0, completed.stderr
    output = json.loads(completed.stdout)
    assert output["decision"] == "block"
    assert "Failed to fetch resultseal" in output["reason"]


def test_missing_package_without_uv_blocks(project: Path, tmp_path: Path) -> None:
    completed = run_hook_without_resultseal(project, tmp_path)
    output = json.loads(completed.stdout)
    assert output["decision"] == "block"
    assert "not importable" in output["reason"]


def test_invalid_contract_blocks_instead_of_passing(project: Path) -> None:
    path = project / ".resultseal" / "contracts" / "mcp__crm__broken.json"
    path.write_text('{"schema_version": "1"}', encoding="utf-8")
    output = run_hook(project, text_blocks({"customer_id": "42"}), "mcp__crm__broken")
    assert output["decision"] == "block"
    assert "could not evaluate" in str(output["reason"])


def test_oversized_contract_blocks_even_when_the_prefix_is_valid_json(project: Path) -> None:
    path = project / ".resultseal" / "contracts" / f"{TOOL}.json"
    path.write_text(json.dumps(CONTRACT) + " " * Limits().max_file_bytes, encoding="utf-8")
    output = run_hook(project, text_blocks({"customer_id": "42", "name": "Ada"}))
    assert output["decision"] == "block"
    assert "LIMIT_EXCEEDED" in str(output["reason"])


@pytest.mark.parametrize(
    "tool_name", ["mcp__crm__list_customers", "Bash", "mcp__../../etc/passwd"]
)
def test_tools_without_a_contract_are_untouched(project: Path, tool_name: str) -> None:
    assert run_hook(project, [], tool_name) == {}


def test_other_events_are_ignored(project: Path) -> None:
    event = {"hook_event_name": "PreToolUse", "cwd": str(project), "tool_name": TOOL}
    completed = subprocess.run(
        [sys.executable, str(HOOK)], input=json.dumps(event),
        capture_output=True, text=True, check=False,
    )
    assert (completed.returncode, completed.stdout) == (0, "")


def load(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_manifests_and_marketplaces_agree() -> None:
    claude = load(PLUGIN / ".claude-plugin" / "plugin.json")
    codex = load(PLUGIN / ".codex-plugin" / "plugin.json")
    assert claude["name"] == codex["name"] == "resultseal"
    assert claude["version"] == codex["version"]

    codex_market_path = REPO_ROOT / ".agents" / "plugins" / "marketplace.json"
    if not codex_market_path.exists():
        pytest.skip("source archives exclude .agents/")
    claude_market = load(REPO_ROOT / ".claude-plugin" / "marketplace.json")
    codex_market = load(codex_market_path)
    assert isinstance(claude_market["plugins"], list)
    assert isinstance(codex_market["plugins"], list)
    [claude_entry] = claude_market["plugins"]
    [codex_entry] = codex_market["plugins"]
    assert claude_entry["name"] == codex_entry["name"] == "resultseal"
    assert (REPO_ROOT / claude_entry["source"]).resolve() == PLUGIN
    assert (REPO_ROOT / codex_entry["source"]["path"]).resolve() == PLUGIN


def test_hook_config_runs_the_bundled_script() -> None:
    config = load(PLUGIN / "hooks" / "hooks.json")
    [entry] = config["hooks"]["PostToolUse"]  # type: ignore[index]
    assert entry["matcher"] == "mcp__.*"
    command = entry["hooks"][0]["command"]
    assert "${CLAUDE_PLUGIN_ROOT}/scripts/resultseal_hook.py" in command


def test_skill_front_matter_names_its_directory() -> None:
    skill = PLUGIN / "skills" / "resultseal-contracts" / "SKILL.md"
    front = re.match(r"---\n(.*?)\n---\n", skill.read_text(encoding="utf-8"), re.DOTALL)
    assert front is not None
    assert "name: resultseal-contracts" in front.group(1)
    assert "description: " in front.group(1)


def _parse_single_stderr_event(stderr: str) -> dict[str, object]:
    lines = stderr.splitlines()
    assert len(lines) == 1, f"expected one stderr JSON line, got: {stderr!r}"
    event = json.loads(lines[0])
    assert isinstance(event, dict)
    assert lines[0] == json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return event


def test_blocked_observation_emits_structured_stderr_event(project: Path) -> None:
    completed = run_hook_raw(project, text_blocks([]))
    assert completed.returncode == 0
    assert json.loads(completed.stdout)["decision"] == "block"
    event = _parse_single_stderr_event(completed.stderr)
    assert event["event_type"] == "resultseal.decision"
    assert event["tool_name"] == TOOL
    assert event["contract"] == f"{TOOL}.json"
    assert event["decision"] == "blocked"
    assert event["truth_state"] == "empty"
    assert event["error_code"] == "EMPTY_WITHOUT_NOT_FOUND_SENTINEL"
    assert event["reason_codes"] == ["EMPTY_WITHOUT_NOT_FOUND_SENTINEL"]
    assert event["tool_call_id"] == "toolu_01"
    fp = event["deterministic_fingerprint"]
    assert isinstance(fp, str) and fp.startswith("sha256:")


def test_sealed_observation_emits_no_stderr_event(project: Path) -> None:
    completed = run_hook_raw(project, text_blocks({"customer_id": "42", "name": "Ada"}))
    assert completed.returncode == 0
    assert completed.stdout == ""
    assert completed.stderr == ""


def test_invalid_contract_emits_structured_error_event(project: Path) -> None:
    path = project / ".resultseal" / "contracts" / "mcp__crm__broken.json"
    path.write_text('{"schema_version": "1"}', encoding="utf-8")
    completed = run_hook_raw(project, text_blocks({"customer_id": "42"}), "mcp__crm__broken")
    assert completed.returncode == 0
    assert json.loads(completed.stdout)["decision"] == "block"
    event = _parse_single_stderr_event(completed.stderr)
    assert event["event_type"] == "resultseal.error"
    assert event["decision"] == "blocked"
    assert event["tool_name"] == "mcp__crm__broken"
    assert event["contract"] == "mcp__crm__broken.json"
    assert event["error_code"] == "CONTRACT_INVALID"
    assert event["reason_codes"] == ["CONTRACT_INVALID"]
    fp = event["deterministic_fingerprint"]
    assert isinstance(fp, str) and fp.startswith("sha256:")
    assert decision_fingerprint(event) == fp  # type: ignore[arg-type]


def test_missing_package_emits_fallback_stderr_error_event(
    project: Path, tmp_path: Path
) -> None:
    completed = run_hook_without_resultseal(project, tmp_path)
    assert completed.returncode == 0
    assert json.loads(completed.stdout)["decision"] == "block"
    event = _parse_single_stderr_event(completed.stderr)
    assert event["event_type"] == "resultseal.error"
    assert event["decision"] == "blocked"
    assert event["tool_name"] == TOOL
    assert event["contract"] == f"{TOOL}.json"
    assert event["error_code"] == "HOOK_PACKAGE_UNAVAILABLE"
    assert event["reason_codes"] == ["HOOK_PACKAGE_UNAVAILABLE"]
    fp = event["deterministic_fingerprint"]
    assert isinstance(fp, str) and fp.startswith("sha256:")
    assert decision_fingerprint(event) == fp  # type: ignore[arg-type]


def test_failed_uv_delegation_emits_fallback_stderr_error_event(
    project: Path, failing_uv_bin: Path
) -> None:
    completed = run_hook_without_resultseal(project, failing_uv_bin)
    assert completed.returncode == 0
    assert json.loads(completed.stdout)["decision"] == "block"
    event = _parse_single_stderr_event(completed.stderr)
    assert event["event_type"] == "resultseal.error"
    assert event["decision"] == "blocked"
    assert event["tool_name"] == TOOL
    assert event["contract"] == f"{TOOL}.json"
    assert event["error_code"] == "HOOK_DELEGATION_FAILED"
    assert event["reason_codes"] == ["HOOK_DELEGATION_FAILED"]
    assert "Failed to fetch resultseal" in str(event["message"])
    fp = event["deterministic_fingerprint"]
    assert isinstance(fp, str) and fp.startswith("sha256:")
    assert decision_fingerprint(event) == fp  # type: ignore[arg-type]
