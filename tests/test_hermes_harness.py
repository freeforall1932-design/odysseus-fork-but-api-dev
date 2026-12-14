"""Hermes ReAct loop: tool use, failure-as-data, compaction, caps."""
from src.hermes_harness import HarnessConfig, HarnessState, run_harness
from src.hermes_tools import WorkspaceTools


async def _collect(task, tools, call, cfg=None):
    return [ev async for ev in run_harness(task, tools, call, cfg or HarnessConfig(max_steps=5))]


def test_tool_then_done(tmp_path):
    tools = WorkspaceTools(tmp_path)
    calls = {"n": 0}

    async def fake(messages, tool_schemas):
        calls["n"] += 1
        if calls["n"] == 1:
            return '```json\n{"tool": "write_file", "args": {"path": "o.txt", "content": "hi"}}\n```'
        return "All done."

    import asyncio
    events = asyncio.run(_collect("write o.txt", tools, fake))
    assert events[-1]["type"] == "done"
    assert events[-1]["final"] == "All done."
    assert tools.read_file("o.txt")["output"] == "hi"
    assert any(e["type"] == "tool" and e["ok"] for e in events)


def test_tool_failure_is_data_not_crash(tmp_path):
    tools = WorkspaceTools(tmp_path)
    calls = {"n": 0}

    async def fake(messages, tool_schemas):
        calls["n"] += 1
        if calls["n"] == 1:
            return '```json\n{"tool": "read_file", "args": {"path": "missing.txt"}}\n```'
        return "Recovered."

    import asyncio
    events = asyncio.run(_collect("read missing", tools, fake))
    assert events[-1]["type"] == "done"
    tool_ev = next(e for e in events if e["type"] == "tool")
    assert tool_ev["ok"] is False  # failure surfaced, loop continued


def test_empty_task_errors(tmp_path):
    tools = WorkspaceTools(tmp_path)

    async def fake(messages, tool_schemas):
        return "x"

    import asyncio
    events = asyncio.run(_collect("  ", tools, fake))
    assert events[0]["type"] == "error"


def test_step_cap_stops_runaway(tmp_path):
    tools = WorkspaceTools(tmp_path)

    async def fake(messages, tool_schemas):
        return '```json\n{"tool": "list_dir", "args": {}}\n```'

    import asyncio
    events = asyncio.run(_collect("loop forever", tools, fake, HarnessConfig(max_steps=2)))
    assert events[-1]["type"] == "error"
    assert "cap reached" in events[-1]["message"]


def test_compaction_summarises_old_results():
    state = HarnessState(messages=[
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "Task: x"},
    ])
    for i in range(5):
        state.messages.append({"role": "user", "content": f"Tool result (t{i}):\n" + "x" * 5000})
    cfg = HarnessConfig(compact_at_chars=1000, keep_recent_results=2)
    assert state.compact(cfg) is True
    assert state.compactions == 1
    # Recent results kept verbatim.
    assert "Tool result (t4)" in state.messages[-1]["content"]
    assert "[compacted" in state.messages[2]["content"]


def test_no_compaction_when_small():
    state = HarnessState(messages=[{"role": "user", "content": "hi"}])
    assert state.compact(HarnessConfig(compact_at_chars=1000)) is False
