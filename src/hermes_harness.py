"""Hermes ReAct harness — paced tool-calling loop that cannot 429-storm.

* ``max_parallel_subagents=1``: one tool call at a time, always. A council
  fan-out or a parallel tool burst is what burns RPM; this loop never does.
* Rolling state + compaction: when the transcript grows past
  ``compact_at_chars`` the oldest tool results are summarised (deterministic
  truncation, never silent loss of the task).
* Tool failures are data: a failing tool (or MCP server, or request) is
  fed back as ``{"ok": false, ...}`` and the loop continues — the Hermes-app
  failure mode where one bad call kills the run is designed out.
* Step/call caps: ``max_steps`` bounds the loop so a runaway model cannot
  burn the daily ``:free`` cap.
* Auto-fill: with no explicit router, the harness builds one from ``.env``
  (``hermes_models.autofill_from_env``) and picks Tier C (fast tool-calling)
  by default. No intervention needed when keys are present.

The LLM call is injected (``call(messages, tools) -> text``) so the loop is
testable without a network; the default is ``HermesRouter.complete``.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional

from src.hermes_tools import (
    TOOL_SCHEMAS,
    WorkspaceTools,
    dispatch_with_retry,
    parse_tool_calls,
)

logger = logging.getLogger(__name__)

CallFn = Callable[[List[Dict[str, str]], Optional[List[Dict]]], Awaitable[str]]

SYSTEM_PROMPT = (
    "You are the Hermes agent inside Odysseus. Work the task step by step using the "
    "workspace tools. Prefer one tool call per turn. When the task is done, answer "
    "with a short summary (no tool call). Never invent file contents — read first."
)


@dataclass
class HarnessConfig:
    max_steps: int = 12
    max_tool_calls: int = 20
    compact_at_chars: int = 24_000
    keep_recent_results: int = 3
    group: str = "hermes-tier-c"   # fast tool-calling tier by default
    temperature: float = 0.3
    max_tokens: int = 2000
    #: Extra attempts for a transient tool failure (0 = no retry).
    tool_retries: int = 1
    #: Stop when the model repeats the same tool call this many times in a row
    #: (same name *and* same arguments) — it is looping, not working.
    max_repeats: int = 2


@dataclass
class HarnessState:
    messages: List[Dict[str, str]] = field(default_factory=list)
    steps: int = 0
    tool_calls: int = 0
    compactions: int = 0
    last_call: str = ""        # signature of the previous tool call
    repeat_streak: int = 0     # how many times in a row it repeated
    done: bool = False
    final: str = ""

    def transcript_chars(self) -> int:
        return sum(len(str(m.get("content", ""))) for m in self.messages)

    def compact(self, cfg: HarnessConfig) -> bool:
        """Summarise old tool results when the transcript is too large.

        Keeps the system prompt, the task, and the most recent
        ``keep_recent_results`` tool results verbatim; older results are
        replaced with a one-line summary. Returns True when compacted.
        """
        if self.transcript_chars() <= cfg.compact_at_chars:
            return False
        # Indices of tool-result messages (user role, tool output).
        tool_idx = [i for i, m in enumerate(self.messages)
                    if m.get("role") == "user" and "Tool result" in str(m.get("content", ""))]
        if len(tool_idx) <= cfg.keep_recent_results:
            return False
        keep = set(tool_idx[-cfg.keep_recent_results:])
        for i in tool_idx:
            if i in keep:
                continue
            content = str(self.messages[i].get("content", ""))
            first_line = content.splitlines()[0][:120] if content else ""
            self.messages[i] = {"role": "user",
                                "content": f"[compacted tool result: {first_line}…]"}
        self.compactions += 1
        return True


def _tool_result_message(name: str, result: Dict[str, Any]) -> Dict[str, str]:
    payload = {"tool": name, "ok": result.get("ok", False),
               "output": result.get("output", ""), "error": result.get("error", "")}
    return {"role": "user", "content": f"Tool result ({name}):\n{json.dumps(payload)[:8000]}"}


def _call_signature(call: Dict[str, Any]) -> str:
    """Stable identity of a tool call: name + canonical arguments."""
    import json

    try:
        args = json.dumps(call.get("args") or {}, sort_keys=True, default=str)
    except (TypeError, ValueError):
        args = str(call.get("args"))
    return f"{call.get('name')}::{args}"


async def run_harness(task: str, tools: WorkspaceTools, call: CallFn,
                      cfg: Optional[HarnessConfig] = None) -> AsyncIterator[Dict[str, Any]]:
    """Yield events: start, step, tool, compact, done (or error).

    ``call(messages, tools)`` returns the model's next text. Native tool
    calls are not assumed — the loop also parses JSON tool blocks, so any
    tier model drives it.
    """
    cfg = cfg or HarnessConfig()
    if not (task or "").strip():
        yield {"type": "error", "message": "Task is empty."}
        return
    state = HarnessState(messages=[
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Task:\n{task.strip()}"},
    ])
    yield {"type": "start", "group": cfg.group, "max_steps": cfg.max_steps,
           "max_tool_calls": cfg.max_tool_calls}

    while state.steps < cfg.max_steps and state.tool_calls < cfg.max_tool_calls:
        state.steps += 1
        if state.compact(cfg):
            yield {"type": "compact", "compactions": state.compactions,
                   "chars": state.transcript_chars()}
        try:
            text = await call(state.messages, TOOL_SCHEMAS)
        except Exception as exc:
            yield {"type": "error", "message": f"Model call failed ({type(exc).__name__})."}
            return
        text = (text or "").strip()
        yield {"type": "step", "step": state.steps, "text": text[:2000]}

        calls = parse_tool_calls(text)
        if not calls:
            state.done = True
            state.final = text
            yield {"type": "done", "steps": state.steps, "tool_calls": state.tool_calls,
                   "compactions": state.compactions, "final": text}
            return

        # max_parallel_subagents=1: exactly one tool call per turn.
        first = calls[0]
        state.tool_calls += 1
        signature = _call_signature(first)
        state.repeat_streak = (state.repeat_streak + 1
                               if signature == state.last_call else 1)
        state.last_call = signature
        result = await dispatch_with_retry(tools, first["name"], first["args"],
                                           retries=cfg.tool_retries)
        yield {"type": "tool", "name": first["name"], "ok": result.get("ok", False),
               "error": result.get("error", ""),
               "output": str(result.get("output", ""))[:2000],
               "repeat": state.repeat_streak if state.repeat_streak > 1 else 0}
        state.messages.append({"role": "assistant", "content": text[:4000]})
        state.messages.append(_tool_result_message(first["name"], result))

        # No-progress guard: the same call twice running means the loop is
        # spinning (wrong path, missing tool, already-done task). Stop and let
        # the model's last reasoning be the answer instead of burning the cap.
        if cfg.max_repeats > 0 and state.repeat_streak >= cfg.max_repeats:
            state.done = True
            state.final = text
            yield {"type": "done", "steps": state.steps, "tool_calls": state.tool_calls,
                   "compactions": state.compactions, "final": text,
                   "stopped": "no_progress",
                   "detail": (f"{first['name']} was called {state.repeat_streak} times "
                              "in a row with identical arguments.")}
            return

    yield {"type": "error",
           "message": f"Stopped after {state.steps} steps / {state.tool_calls} tool calls (cap reached)."}


def default_call(router=None, *, group: str = "hermes-tier-c",
                 temperature: float = 0.3, max_tokens: int = 2000) -> CallFn:
    """Build the default ``call`` from a :class:`HermesRouter` (auto-fill)."""
    from src.hermes_router import HermesRouter
    active = router or HermesRouter()

    async def call(messages: List[Dict[str, str]], tools: Optional[List[Dict]] = None) -> str:
        return await active.complete(group, messages, temperature=temperature,
                                     max_tokens=max_tokens, tools=tools)
    return call
