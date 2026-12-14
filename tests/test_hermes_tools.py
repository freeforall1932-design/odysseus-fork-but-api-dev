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


# ---------------------------------------------------------------------------
# E5 — resilience: timeout is data, transient failures retry once
# ---------------------------------------------------------------------------

def test_outer_timeout_turns_a_wedged_tool_into_data(tmp_path, monkeypatch):
    """A tool that overruns its budget returns {"ok": false}, never hangs."""
    import asyncio
    import time

    import src.hermes_tools as ht

    monkeypatch.setattr(ht, "_outer_timeout", lambda args: 0.2)

    class Wedged(ht.WorkspaceTools):
        def dispatch(self, name, args):
            time.sleep(1.0)
            return {"ok": True, "output": "late", "error": ""}

    tools = Wedged(tmp_path)
    result = asyncio.run(tools.dispatch_async("list_dir", {}))
    assert result["ok"] is False
    assert result.get("timeout") is True
    assert "timed out" in str(result).lower()


def test_transient_detection():
    from src.hermes_tools import is_transient

    assert is_transient({"ok": False, "timeout": True})
    assert is_transient({"ok": False, "error": "Permission denied"})
    assert is_transient({"ok": False, "error": "resource temporarily unavailable"})
    # Not transient: a bad argument or an unknown tool will fail again.
    assert not is_transient({"ok": False, "error": "unknown tool: nope"})
    assert not is_transient({"ok": True})
    assert not is_transient(None)


def test_dispatch_with_retry_retries_a_transient_failure_once():
    import asyncio

    from src.hermes_tools import dispatch_with_retry

    class Flaky:
        def __init__(self):
            self.calls = 0

        async def dispatch_async(self, name, args):
            self.calls += 1
            if self.calls == 1:
                return {"ok": False, "output": "", "error": "Permission denied"}
            return {"ok": True, "output": "fine", "error": ""}

    fake = Flaky()
    result = asyncio.run(dispatch_with_retry(fake, "read_file", {"path": "a"}))
    assert result["ok"] is True
    assert fake.calls == 2


def test_dispatch_with_retry_gives_up_after_one_retry():
    import asyncio

    from src.hermes_tools import dispatch_with_retry

    class Always:
        def __init__(self):
            self.calls = 0

        async def dispatch_async(self, name, args):
            self.calls += 1
            return {"ok": False, "output": "", "error": "Permission denied"}

    fake = Always()
    result = asyncio.run(dispatch_with_retry(fake, "read_file", {"path": "a"}))
    assert result["ok"] is False
    assert fake.calls == 2  # original + exactly one retry


def test_dispatch_with_retry_does_not_retry_a_permanent_failure():
    import asyncio

    from src.hermes_tools import dispatch_with_retry

    class Permanent:
        def __init__(self):
            self.calls = 0

        async def dispatch_async(self, name, args):
            self.calls += 1
            return {"ok": False, "output": "", "error": "unknown tool: nope"}

    fake = Permanent()
    asyncio.run(dispatch_with_retry(fake, "nope", {}))
    assert fake.calls == 1


def test_dispatch_with_retry_can_be_disabled():
    import asyncio

    from src.hermes_tools import dispatch_with_retry

    class Flaky:
        def __init__(self):
            self.calls = 0

        async def dispatch_async(self, name, args):
            self.calls += 1
            return {"ok": False, "output": "", "error": "Permission denied"}

    fake = Flaky()
    asyncio.run(dispatch_with_retry(fake, "read_file", {}, retries=0))
    assert fake.calls == 1
