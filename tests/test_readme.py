"""README code must run: every ```python block executes, top to bottom.

Lines written as ``<expression>  # -> <literal>`` are also evaluated and
compared with the literal, so the documented results cannot drift.
"""

from __future__ import annotations

import ast
import re
from html import unescape
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
BLOCKS = re.findall(r"```python\n(.*?)```", README, flags=re.DOTALL)
CLAIM = re.compile(r"^(?P<expr>\S.*?)\s+# -> (?P<expected>.+)$")


def _claims(block: str) -> list[tuple[str, object]]:
    claims = []
    for line in block.splitlines():
        match = CLAIM.match(line)
        if match is None:
            continue
        try:
            expected = ast.literal_eval(match["expected"])
        except (ValueError, SyntaxError):
            continue  # not a literal, e.g. an enum member
        claims.append((match["expr"], expected))
    return claims


def test_readme_has_python_examples() -> None:
    assert len(BLOCKS) >= 4


def test_playground_shares_the_runnable_quickstart() -> None:
    page = (REPO_ROOT / "docs/index.html").read_text(encoding="utf-8")
    sample = re.search(r'<code id="code-python">(.*?)</code>', page, re.DOTALL)
    assert sample is not None
    assert unescape(sample[1]).strip() == BLOCKS[0].strip()


def test_readme_python_blocks_run_and_their_results_hold(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    # A wheel install doesn't provide an examples/ directory.
    monkeypatch.chdir(tmp_path)
    namespace: dict[str, object] = {}
    checked = 0
    for block in BLOCKS:
        exec(compile(block, "README.md", "exec"), namespace)
        for expression, expected in _claims(block):
            assert eval(expression, namespace) == expected, expression
            checked += 1
    assert checked >= 4
    output = capsys.readouterr().out
    assert "revision-9 blocked STALE_OBSERVATION" in output
    assert "revision-12 sealed SEALED_WITH_REQUIRED_EVIDENCE" in output
    assert "observation blocked as empty: EMPTY_WITHOUT_NOT_FOUND_SENTINEL" in output
