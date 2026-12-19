#!/usr/bin/env python3
"""Check MCP tool results in a Claude Code or Codex PostToolUse hook.

The hook reads the hook event JSON on stdin. A tool is guarded only when the
project holds a contract named after it, for example
``.resultseal/contracts/mcp__crm__get_customer.json``. Every other tool call
passes through untouched. A guarded result that does not seal is answered
with ``{"decision": "block", "reason": ...}``, which both hosts show to the
model in place of (Codex) or next to (Claude Code) the raw result.

The package checks the host's ``tool_response`` with the same MCP helper as
Python clients. When the host supplies no observed source or target, the
contract references only label the decision.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from resultseal import Contract

CONTRACT_DIR = Path(".resultseal") / "contracts"
CONTRACT_SUFFIXES = (".json", ".yaml", ".yml")
MIN_MINOR = 5
PACKAGE_REQUIREMENT = f"resultseal>=0.{MIN_MINOR},<1"


def find_contract(event: dict[str, object]) -> Path | None:
    tool_name = event.get("tool_name")
    if not isinstance(tool_name, str) or not tool_name.startswith("mcp__"):
        return None
    if "/" in tool_name or "\\" in tool_name:
        return None
    project = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd")
    if not isinstance(project, str) or not project:
        return None
    for suffix in CONTRACT_SUFFIXES:
        candidate = Path(project) / CONTRACT_DIR / f"{tool_name}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def load_hook_contract(path: Path, tool_name: str) -> Contract:
    """Allow hook contracts to use the tool name for a missing source or target."""
    from resultseal.contracts import load_contract_data
    from resultseal.limits import Limits
    from resultseal.safeio import load_json, load_yaml, read_bounded

    limits = Limits()
    loader = load_json if path.suffix == ".json" else load_yaml
    doc = loader(read_bounded(path, limits), limits)
    if isinstance(doc, dict):
        doc.setdefault("source_ref", tool_name)
        doc.setdefault("target_ref", tool_name)
    return load_contract_data(doc, limits)


def block(reason: str) -> None:
    print(json.dumps({"decision": "block", "reason": reason}))


def _canonical_json(payload: Mapping[str, object]) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _emit_stderr_json(payload: Mapping[str, object]) -> None:
    """Write one compact single-line canonical JSON event to stderr."""
    sys.stderr.write(_canonical_json(payload) + "\n")


def _fallback_error_event(
    *, tool_name: str, contract: str | None, error_code: str, message: str
) -> dict[str, object]:
    """Match ``report.build_error_event`` via stdlib when resultseal is unavailable."""
    event: dict[str, object] = {
        "event_type": "resultseal.error",
        "decision": "blocked",
        "tool_name": tool_name,
        "contract": contract,
        "error_code": error_code,
        "reason_codes": [error_code],
        "message": message[:240],
        "resultseal_version": "unknown",
    }
    digest = hashlib.sha256(_canonical_json(event).encode("utf-8")).hexdigest()
    event["deterministic_fingerprint"] = f"sha256:{digest}"
    return event


def _cli_interpreter() -> str | None:
    """The Python that runs a ``pipx`` / ``uv tool`` install of the ``resultseal`` CLI."""
    cli = shutil.which("resultseal")
    if cli is None:
        return None
    try:
        with open(cli, "rb") as handle:
            first_line = handle.readline().decode("utf-8", "replace").strip()
    except OSError:
        return None
    interpreter = first_line[2:].strip() if first_line.startswith("#!") else ""
    if not interpreter or " " in interpreter or not os.path.isfile(interpreter):
        return None
    return interpreter


def _runner() -> list[str] | None:
    """Prefer the CLI's interpreter, then fall back to uv if available."""
    interpreter = _cli_interpreter()
    if interpreter is not None:
        return [interpreter, __file__]
    uv = shutil.which("uv")
    if uv is not None:
        return [
            uv,
            "run",
            "--quiet",
            "--no-project",
            "--with",
            PACKAGE_REQUIREMENT,
            "python",
            __file__,
        ]
    return None


def _delegate(command: list[str], stdin_text: str, tool_name: str, contract_name: str) -> None:
    try:
        completed = subprocess.run(
            command,
            input=stdin_text,
            capture_output=True,
            text=True,
            env={**os.environ, "RESULTSEAL_HOOK_DELEGATED": "1"},
            check=False,
        )
    except OSError as exc:
        detail = str(exc)
    else:
        if completed.returncode == 0:
            sys.stdout.write(completed.stdout)
            if completed.stderr:
                sys.stderr.write(completed.stderr)
            return
        lines = completed.stderr.strip().splitlines()
        detail = lines[-1] if lines else "no error output"
    block(
        f"ResultSeal guards {tool_name} but could not run its check "
        f"({detail[:200]}). Do not treat this tool result as verified."
    )
    _emit_stderr_json(
        _fallback_error_event(
            tool_name=tool_name,
            contract=contract_name,
            error_code="HOOK_DELEGATION_FAILED",
            message=detail,
        )
    )


def main(stdin_text: str) -> int:
    try:
        event = json.loads(stdin_text)
    except ValueError:
        return 0
    if not isinstance(event, dict) or event.get("hook_event_name") != "PostToolUse":
        return 0
    contract_path = find_contract(event)
    if contract_path is None:
        return 0
    tool_name = str(event["tool_name"])

    try:
        import resultseal
        from resultseal.report import build_error_event, render_json
    except ImportError:
        command = None if os.environ.get("RESULTSEAL_HOOK_DELEGATED") else _runner()
        if command is not None:
            _delegate(command, stdin_text, tool_name, contract_path.name)
            return 0
        block(
            f"ResultSeal guards {tool_name} ({contract_path}) but the "
            "resultseal package is not importable by this hook. Install uv "
            "(https://docs.astral.sh/uv/) or run `pipx install resultseal`. Do not "
            "treat this tool result as verified."
        )
        _emit_stderr_json(
            _fallback_error_event(
                tool_name=tool_name,
                contract=contract_path.name,
                error_code="HOOK_PACKAGE_UNAVAILABLE",
                message="resultseal package is not importable by this hook",
            )
        )
        return 0

    # An older helper can silently accept malformed MCP error flags.
    version = re.fullmatch(r"0\.(\d+)\.\d+", resultseal.__version__)
    if version is None or int(version[1]) < MIN_MINOR:
        message = (
            f"ResultSeal {resultseal.__version__} is incompatible with this hook. "
            f'Run python3 -m pip install --upgrade "{PACKAGE_REQUIREMENT}" '
            "in the host environment before using this result."
        )
        block(message)
        _emit_stderr_json(
            build_error_event(
                tool_name=tool_name,
                contract=contract_path.name,
                error_code="HOOK_PACKAGE_INCOMPATIBLE",
                message=message,
                resultseal_version=resultseal.__version__,
            )
        )
        return 0

    try:
        contract = load_hook_contract(contract_path, tool_name)
        call_id = event.get("tool_use_id")
        result = resultseal.check_mcp_result(
            event.get("tool_response"),
            contract,
            tool_name=tool_name,
            tool_call_id=call_id if isinstance(call_id, str) else None,
        )
    except (resultseal.ResultSealError, OSError) as exc:
        block(
            f"ResultSeal could not evaluate {tool_name} against "
            f"{contract_path}: {exc}. Do not treat this tool result as verified."
        )
        error_code = exc.code if isinstance(exc, resultseal.ResultSealError) else "HOOK_IO_ERROR"
        _emit_stderr_json(
            build_error_event(
                tool_name=tool_name,
                error_code=error_code,
                message=str(exc),
                contract=contract_path.name,
                resultseal_version=resultseal.__version__,
            )
        )
        return 0

    if not result.sealed:
        codes = ", ".join(result.reason_codes)
        block(
            f"ResultSeal blocked this {tool_name} result as "
            f"{result.truth_state.value} ({codes}) under {contract_path.name}. "
            "Do not report it as found, absent or done. Explain what remains "
            "unverified and check for side effects before retrying."
        )
        sys.stderr.write(
            render_json(result.event(contract_name=contract_path.name)) + "\n"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.stdin.read()))
