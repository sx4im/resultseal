"""Guard an OpenAI Agents SDK tool result before it reaches the model.

Install ``openai-agents`` with ``pip install openai-agents`` to run the complete
example. The guard raises ResultSeal's block reason for incomplete results;
the tool's ``failure_error_function`` forwards that reason to the model while
internal exceptions keep the SDK's generic message.

The SDK import stays inside :func:`build_tool`, so this module and its guard
remain usable when the optional package is not installed.
"""

from __future__ import annotations

from pathlib import Path

import resultseal
from resultseal import BlockedObservation

CONTRACT = resultseal.load_contract(Path(__file__).with_name("customer_contract.json"))


def guard_search_result(result: object) -> object:
    """Return *result* only if it seals as customer 42's complete record."""
    return resultseal.seal(
        {
            "kind": "json",
            "source_ref": "mcp://crm-server",
            "target_ref": "customer:42",
            "tool_name": "search_customer",
            "body": result,
        },
        CONTRACT,
    )


def tool_failure_error(_context: object, error: Exception) -> str:
    """Forward ResultSeal block reasons and hide unrelated internal errors."""
    if isinstance(error, BlockedObservation):
        return str(error)
    return "An error occurred while running the tool."


def build_tool():  # type annotations would require an optional dependency
    """Create an OpenAI Agents SDK tool whose output is sealed before the model sees it."""
    from agents import function_tool

    @function_tool(failure_error_function=tool_failure_error)
    def search_customer(query: str) -> dict:
        """Search the customer database.

        Args:
            query: Free-text description of the customer to look up.
        """
        del query
        database_result: list[object] = []
        return guard_search_result(database_result)

    return search_customer


if __name__ == "__main__":
    import asyncio

    from agents.tool_context import ToolContext

    async def verify_tool() -> None:
        tool = build_tool()
        context = ToolContext(
            None,
            tool_name="search_customer",
            tool_call_id="offline-verification",
            tool_arguments='{"query":"customer 42"}',
        )
        print(await tool.on_invoke_tool(context, '{"query":"customer 42"}'))

    asyncio.run(verify_tool())
