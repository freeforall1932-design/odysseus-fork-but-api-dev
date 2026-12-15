# tests/test_mcp_call_timeout.py
"""Track E5 — a hung MCP server must not wedge the agent loop.

The browser MCP server was already bounded (and never replayed, because page
state is unknown). Every other server now has the same ceiling: the call
returns an error the model can read, the wedged session is dropped so the next
attempt reconnects cleanly, and the failure is tagged ``mcp_timeout``.
"""
import asyncio

import pytest


def test_mcp_call_timeout_default_and_env(monkeypatch):
    from src.mcp_manager import mcp_call_timeout

    monkeypatch.delenv("ODYSSEUS_MCP_CALL_TIMEOUT_S", raising=False)
    assert mcp_call_timeout() == 60.0

    monkeypatch.setenv("ODYSSEUS_MCP_CALL_TIMEOUT_S", "2.5")
    assert mcp_call_timeout() == 2.5

    # Bad or non-positive values fall back to the default rather than 0
    # (which would abort every call instantly).
    monkeypatch.setenv("ODYSSEUS_MCP_CALL_TIMEOUT_S", "0")
    assert mcp_call_timeout() == 60.0
    monkeypatch.setenv("ODYSSEUS_MCP_CALL_TIMEOUT_S", "abc")
    assert mcp_call_timeout() == 60.0


def test_transient_detection():
    from src.mcp_manager import mcp_failure_is_transient

    assert mcp_failure_is_transient("Connection closed")
    assert mcp_failure_is_transient("request timed out")
    assert mcp_failure_is_transient("MCP server not connected: foo")
    assert not mcp_failure_is_transient("unknown tool: nope")
    assert not mcp_failure_is_transient("")


def test_non_browser_mcp_call_times_out_and_drops_the_session(monkeypatch):
    from src.mcp_manager import McpManager

    manager = McpManager()
    calls = []

    class _Session:
        async def call_tool(self, name, arguments):
            calls.append(name)
            await asyncio.sleep(3600)

    manager._sessions["decepticon"] = _Session()
    monkeypatch.setenv("ODYSSEUS_MCP_CALL_TIMEOUT_S", "0.05")

    result = asyncio.run(manager.call_tool("mcp__decepticon__status", {}))

    assert result["exit_code"] == 1
    assert result["failure_kind"] == "mcp_timeout"
    assert "timed out after 0.05s" in result["error"]
    assert calls == ["status"]
    # The wedged session was dropped so the next call reconnects rather than
    # reusing a half-dead pipe.
    assert "decepticon" not in manager._sessions


def test_mcp_call_still_returns_a_normal_result(monkeypatch):
    from src.mcp_manager import McpManager

    manager = McpManager()

    class _Content:
        text = "hello"

    class _Result:
        content = [_Content()]
        isError = False

    class _Session:
        async def call_tool(self, name, arguments):
            return _Result()

    manager._sessions["demo"] = _Session()
    monkeypatch.setenv("ODYSSEUS_MCP_CALL_TIMEOUT_S", "5")

    result = asyncio.run(manager.call_tool("mcp__demo__echo", {"x": 1}))
    assert result["exit_code"] == 0
    assert result["stdout"] == "hello"
    # A healthy call leaves the session in place.
    assert "demo" in manager._sessions
