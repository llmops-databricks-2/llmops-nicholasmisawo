"""Tests for calling MCP clients, whose synchronous methods use asyncio.run, from any context."""

import asyncio

import pytest

from fcr_curator.mcp import McpToolError, create_managed_exec_fn, outside_event_loop


async def answer() -> int:
    """Return 42, as an MCP client's coroutine would return its result."""
    return 42


def test_outside_event_loop_calls_directly_when_no_loop_is_running() -> None:
    """From a laptop script, the call runs as is."""
    assert outside_event_loop(lambda: asyncio.run(answer())) == 42


def test_outside_event_loop_lets_asyncio_run_work_inside_a_running_loop() -> None:
    """In a notebook, where a loop is already running, asyncio.run would fail; a worker thread avoids that."""

    async def notebook_cell() -> int:
        return outside_event_loop(lambda: asyncio.run(answer()))

    assert asyncio.run(notebook_cell()) == 42


def test_mcp_tool_failure_is_raised_as_a_tool_error_naming_the_cause(monkeypatch: pytest.MonkeyPatch) -> None:
    """The MCP client wraps a failed call in an exception group; the tool reports the error inside it."""

    class FailingClient:
        def __init__(self, server_url: str, workspace_client: object) -> None: ...

        def call_tool(self, name: str, arguments: dict) -> None:
            raise ExceptionGroup("unhandled errors in a TaskGroup", [ValueError("conversation_id is required")])

    monkeypatch.setattr("fcr_curator.mcp.DatabricksMCPClient", FailingClient)
    poll_response = create_managed_exec_fn("https://host/api/2.0/mcp/genie/space", "poll_response", w=None)

    with pytest.raises(McpToolError, match="poll_response failed: conversation_id is required"):
        poll_response(conversation_id="", message_id="")
