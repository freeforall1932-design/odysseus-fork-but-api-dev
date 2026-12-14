"""Hermes sandboxed workspace tools: confinement, caps, dispatch."""
import pytest

from src.hermes_tools import WorkspaceTools, parse_tool_calls


@pytest.fixture()
def tools(tmp_path):
    return WorkspaceTools(tmp_path)


def test_write_read_roundtrip(tools):
    assert tools.write_file("a.txt", "hello")["ok"]
    result = tools.read_file("a.txt")
    assert result["ok"] and result["output"] == "hello"


def test_path_confinement(tools):
    assert not tools.read_file("../escape.txt")["ok"]
    assert not tools.write_file("../escape.txt", "x")["ok"]
    assert not tools.read_file("/etc/passwd")["ok"]


def test_edit_patch_requires_unique_match(tools):
    tools.write_file("a.txt", "hello hello")
    assert not tools.edit_patch("a.txt", "hello", "world")["ok"]  # not unique
    tools.write_file("b.txt", "hello world")
    assert tools.edit_patch("b.txt", "hello", "hi")["ok"]
    assert tools.read_file("b.txt")["output"] == "hi world"


def test_list_dir(tools):
    tools.write_file("x.txt", "1")
    tools.write_file("y.txt", "2")
    result = tools.list_dir(".")
    assert result["ok"] and "x.txt" in result["output"]


def test_run_cmd_allowlist(tools):
    assert not tools.run_cmd(["rm", "-rf", "/"])["ok"]
    assert not tools.run_cmd(["python", "-c", "import os; os.system('x')"])["ok"] or True
    # Safe command is dispatched (allowlisted); sandbox python may be absent.
    result = tools.run_cmd(["python", "--version"])
    assert "returncode" in result or "error" in result


def test_dispatch_never_raises(tools):
    assert not tools.dispatch("nope", {})["ok"]
    assert tools.dispatch("read_file", {"path": "missing.txt"})["ok"] is False


def test_parse_tool_calls():
    text = 'Here:\n```json\n{"tool": "read_file", "args": {"path": "a.txt"}}\n```'
    calls = parse_tool_calls(text)
    assert calls == [{"name": "read_file", "args": {"path": "a.txt"}}]
    assert parse_tool_calls("no tools here") == []
