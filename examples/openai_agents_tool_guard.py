"""Guard an OpenAI Agents SDK tool result before it reaches the model.

Install the SDK with ``pip install openai-agents`` and run
``python examples/openai_agents_tool_guard.py``. This calls the tool directly,
without an API key or model. The guard also works without the optional SDK.

The tool's ``failure_error_function`` returns the block reason as the tool output.
An empty lookup returns ``observation blocked as empty: EMPTY_WITHOUT_NOT_FOUND_SENTINEL``.
Other exceptions return a generic message so internal details stay private.
"""

from __future__ import annotations

from pathlib import Path

import resultseal
from resultseal import BlockedObservation

CONTRACT = resultseal.load_contract(Path(__file__).with_name("customer_contract.json"))


def guard_search_result(result: object) -> object:
    """Require the returned ID to match customer 42 and the name key to be present."""
    customer_id = result.get("customer_id") if isinstance(result, dict) else None
    target_ref = "unknown-customer"
    if isinstance(customer_id, str) and customer_id.strip():
        target_ref = f"customer:{customer_id}"

    return resultseal.seal(
        {
            "kind": "json",
            "source_ref": "mcp://crm-server",
            "target_ref": target_ref,
            "tool_name": "get_customer_42",
            "body": result,
        },
        CONTRACT,
    )


def tool_error(_context: object, error: Exception) -> str:
    """Expose only the truth state and reason codes from a blocked observation."""
    if isinstance(error, BlockedObservation):
        return str(error)
    return "An error occurred while running the tool."


def build_tool():
    """Build the tool without requiring the SDK to import the guard."""
    from agents import function_tool

    @function_tool(failure_error_function=tool_error)
    def get_customer_42() -> object:
        """Look up customer 42 in the CRM."""
        database_result: list[object] = []
        return guard_search_result(database_result)

    return get_customer_42


if __name__ == "__main__":
    import asyncio

    from agents import function_span
    from agents.tool_context import ToolContext

    tool = build_tool()
    context = ToolContext(
        context=None, tool_name=tool.name, tool_call_id="call_1", tool_arguments="{}"
    )
    # Give the SDK a place to attach the tool error without exporting a trace.
    with function_span(tool.name, disabled=True):
        print(asyncio.run(tool.on_invoke_tool(context, context.tool_arguments)))
