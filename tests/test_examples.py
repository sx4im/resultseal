"""Exercise the shipped contracts, adapter inputs and framework-free guards."""

from __future__ import annotations

import json
import runpy
from datetime import UTC, datetime
from pathlib import Path

import pytest

from resultseal import load_contract
from resultseal.canonical import content_hash
from resultseal.normalize import normalize
from resultseal.rules import ReferenceClock

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = REPO_ROOT / "examples"

CLOCK = ReferenceClock(now=datetime(2026, 8, 21, 10, 0, 1, tzinfo=UTC))


def test_http_empty_example_hashes_its_body() -> None:
    """The HTTP adapter hashes the body field; the example must carry one.

    http_empty.json demonstrates that an empty HTTP 200 cannot become
    not_found, so its content hash must cover the empty body it ships —
    not the null a missing field would produce.
    """
    raw = json.loads((EXAMPLES / "http_empty.json").read_text(encoding="utf-8"))
    normalization = normalize(raw, CLOCK)
    assert normalization.envelope.content_hash == content_hash("")


def test_freshness_window_example_boundaries() -> None:
    """The runnable example seals at 60 seconds and blocks older/future observations."""
    namespace = runpy.run_path(str(EXAMPLES / "freshness_window.py"))
    outcomes = namespace["OUTCOMES"]

    exactly_60 = outcomes["exactly 60 seconds old"]
    assert exactly_60.decision.value == "sealed"
    assert exactly_60.truth_state.value == "sealed"
    assert exactly_60.reason_codes == ("SEALED_WITH_REQUIRED_EVIDENCE",)

    old = outcomes["61 seconds old"]
    assert old.decision.value == "blocked"
    assert old.truth_state.value == "stale"
    assert old.reason_codes == ("STALE_OBSERVATION",)

    future = outcomes["future timestamp"]
    assert future.decision.value == "blocked"
    assert future.truth_state.value == "stale"
    assert future.reason_codes == ("STALE_OBSERVATION",)


@pytest.mark.parametrize(
    "example", sorted(EXAMPLES.glob("*.json")), ids=lambda p: p.name
)
def test_json_example_loads_at_runtime(example: Path) -> None:
    raw = json.loads(example.read_text(encoding="utf-8"))
    if "claim_type" in raw:
        assert load_contract(example).claim_type.value == raw["claim_type"]
        return
    normalization = normalize(raw, CLOCK)
    assert normalization.envelope.transport_state is not None


FRAMEWORK_GUARDS = [
    ("autogen_tool_guard.py", "guard_search_result"),
    ("crewai_tool_guard.py", "guard_search_result"),
    ("langchain_tool_guard.py", "guard_search_result"),
    ("langgraph_tool_guard.py", "guard_search_result"),
    ("llamaindex_tool_guard.py", "guard_search_result"),
    ("openai_agents_tool_guard.py", "guard_search_result"),
    ("pydantic_ai_guard.py", "guard_customer_result"),
    ("smolagents_tool_guard.py", "guard_search_result"),
]


@pytest.mark.parametrize(("filename", "guard_name"), FRAMEWORK_GUARDS)
def test_framework_guard_checks_customer_record(filename: str, guard_name: str) -> None:
    namespace = runpy.run_path(str(EXAMPLES / filename))
    guard = namespace[guard_name]
    blocked = namespace["BlockedObservation"]
    with pytest.raises(blocked, match="EMPTY_WITHOUT_NOT_FOUND_SENTINEL"):
        guard([])
    with pytest.raises(blocked, match="MISSING_REQUIRED_FIELD"):
        guard({"customer_id": "42"})
    with pytest.raises(blocked, match="EMPTY_REQUIRED_FIELD"):
        guard({"customer_id": "42", "name": " "})
    record = {"customer_id": "42", "name": "Ada"}
    assert guard(record) == record


@pytest.mark.parametrize(("filename", "guard_name"), FRAMEWORK_GUARDS)
@pytest.mark.parametrize(
    ("record", "observed_target"),
    [
        ({"customer_id": "7", "name": "Bea"}, "customer:7"),
        ({"name": "Bea"}, "unknown-customer"),
        ({"customer_id": None, "name": "Bea"}, "unknown-customer"),
        ({"customer_id": "", "name": "Bea"}, "unknown-customer"),
        ({"customer_id": 42, "name": "Bea"}, "unknown-customer"),
        ([{"customer_id": "42", "name": "Ada"}], "unknown-customer"),
    ],
)
def test_framework_guard_rejects_wrong_or_unknown_customer(
    filename: str, guard_name: str, record: object, observed_target: str
) -> None:
    namespace = runpy.run_path(str(EXAMPLES / filename))
    with pytest.raises(namespace["BlockedObservation"]) as blocked:
        namespace[guard_name](record)
    assert blocked.value.result.envelope.target_ref == observed_target
    assert str(blocked.value) == "observation blocked as source_mismatch: TARGET_MISMATCH"


def test_autogen_tool_blocks_its_empty_database_result() -> None:
    namespace = runpy.run_path(str(EXAMPLES / "autogen_tool_guard.py"))
    with pytest.raises(namespace["BlockedObservation"], match="EMPTY_WITHOUT_NOT_FOUND_SENTINEL"):
        namespace["search_customer"]("customer 42")


def test_openai_tool_explains_blocks_and_hides_internal_errors() -> None:
    example = runpy.run_path(str(EXAMPLES / "openai_agents_tool_guard.py"))
    tool_error = example["tool_error"]
    with pytest.raises(example["BlockedObservation"]) as blocked:
        example["guard_search_result"]([])
    message = tool_error(None, blocked.value)
    assert message == str(blocked.value)
    assert "EMPTY_WITHOUT_NOT_FOUND_SENTINEL" in message
    assert tool_error(None, RuntimeError("internal detail")) == (
        "An error occurred while running the tool."
    )


def test_langchain_example_docstring_documents_installation() -> None:
    """The example's module docstring instructs how to install optional dependencies."""
    doc = (EXAMPLES / "langchain_tool_guard.py").read_text(encoding="utf-8")
    assert "Install ``langchain-core``" in doc
    assert "search_customer.invoke" in doc or "build_tool().invoke" in doc


def test_llamaindex_example_docstring_documents_installation() -> None:
    """The example documents how to install the optional LlamaIndex dependency."""
    doc = (EXAMPLES / "llamaindex_tool_guard.py").read_text(encoding="utf-8")
    assert "Install ``llama-index-core``" in doc
    assert "FunctionTool" in doc


def test_crewai_example_docstring_documents_installation() -> None:
    """The example's module docstring instructs how to install optional dependencies."""
    doc = (EXAMPLES / "crewai_tool_guard.py").read_text(encoding="utf-8")
    assert "Install ``crewai``" in doc
    assert "search_customer.run" in doc or "build_tool().run" in doc


def test_langgraph_example_docstring_documents_installation() -> None:
    """The example documents its optional LangGraph dependencies."""
    doc = (EXAMPLES / "langgraph_tool_guard.py").read_text(encoding="utf-8")
    assert "Install ``langgraph`` and ``langchain-core``" in doc
    assert "ToolNode" in doc


def test_autogen_example_docstring_documents_installation() -> None:
    """The example documents its optional AutoGen dependencies."""
    doc = (EXAMPLES / "autogen_tool_guard.py").read_text(encoding="utf-8")
    assert "Install ``autogen-agentchat`` and ``autogen-ext``" in doc
    assert "AssistantAgent" in doc


def test_smolagents_example_docstring_documents_installation() -> None:
    """The example documents its optional smolagents dependency."""
    doc = (EXAMPLES / "smolagents_tool_guard.py").read_text(encoding="utf-8")
    assert "Install ``smolagents``" in doc
    assert "from smolagents import tool" in doc


def test_openai_agents_example_docstring_documents_installation() -> None:
    """The example documents the optional OpenAI Agents SDK dependency."""
    doc = runpy.run_path(str(EXAMPLES / "openai_agents_tool_guard.py"))["__doc__"]
    assert "pip install openai-agents" in doc
    assert "failure_error_function" in doc
    assert "EMPTY_WITHOUT_NOT_FOUND_SENTINEL" in doc
