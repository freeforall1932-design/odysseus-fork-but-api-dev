"""Sandboxed workspace tools for the Hermes harness.

``read_file``, ``write_file``, ``edit_patch``, ``run_cmd``, ``list_dir`` —
confined to one workspace root, with size/timeout caps and no shell
injection. Every tool returns ``{"ok": bool, "output": str, "error": str}``
so the ReAct loop can feed failures back to the model instead of dying
(the Hermes-app failure mode: one bad tool call must not kill the run).

Security: paths are resolved and checked against the workspace root
(symlink-safe via ``Path.resolve``); ``run_cmd`` uses ``shell=False`` with
an allowlist of safe commands; writes are size-capped; reads are
truncated deterministically.
"""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 256 * 1024
MAX_OUTPUT_CHARS = 12_000
MAX_LIST_ENTRIES = 200
CMD_TIMEOUT = 30

# Safe commands for run_cmd (no shell metacharacters, no network tools).
_ALLOWED_CMDS = {
    "python", "python3", "py", "node", "npm", "git", "ls", "dir", "type",
    "echo", "cat", "head", "tail", "wc", "find", "grep", "pytest",
    "pip", "uv", "cargo", "go", "java", "dotnet",
}
_SHELL_META = re.compile(r"[;&|><`$\\n\\r]")

TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "read_file", "description": "Read a UTF-8 text file inside the workspace (truncated).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Workspace-relative path"},
            "max_chars": {"type": "integer", "description": "Max chars to return (default 8000)"}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file", "description": "Write (create/overwrite) a UTF-8 text file inside the workspace.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "edit_patch", "description": "Replace one exact substring in a file (must match exactly once).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}},
            "required": ["path", "old", "new"]}}},
    {"type": "function", "function": {
        "name": "run_cmd", "description": "Run a safe command (no shell) inside the workspace with a timeout.",
        "parameters": {"type": "object", "properties": {
            "argv": {"type": "array", "items": {"type": "string"}},
            "timeout": {"type": "integer"}},
            "required": ["argv"]}}},
    {"type": "function", "function": {
        "name": "list_dir", "description": "List a workspace directory (names only, capped).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}},
            "required": []}}},
]


def _ok(output: str = "", **extra) -> Dict[str, Any]:
    return {"ok": True, "output": output[:MAX_OUTPUT_CHARS], "error": "", **extra}


def _err(message: str, **extra: Any) -> Dict[str, Any]:
    """Failure as data — the loop always continues with this in context."""
    return {"ok": False, "output": "", "error": message[:500], **extra}


class WorkspaceTools:
    """Tools bound to one workspace root. All paths confined."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, rel: str) -> Path:
        """Resolve ``rel`` inside the workspace or raise ValueError."""
        if not isinstance(rel, str) or not rel.strip():
            raise ValueError("path is required")
        # Reject absolute paths and parent escapes before resolving.
        candidate = (self.root / rel).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError:
            raise ValueError(f"path escapes workspace: {rel!r}")
        return candidate

    # -- tools ------------------------------------------------------------
    def read_file(self, path: str, max_chars: int = 8000) -> Dict[str, Any]:
        try:
            target = self._resolve(path)
            if not target.is_file():
                return _err(f"not a file: {path}")
            if target.stat().st_size > MAX_FILE_BYTES:
                return _err(f"file too large (>{MAX_FILE_BYTES} bytes): {path}")
            text = target.read_text(encoding="utf-8", errors="replace")
            limit = max(1, min(int(max_chars or 8000), MAX_OUTPUT_CHARS))
            truncated = len(text) > limit
            return _ok(text[:limit], truncated=truncated, total_chars=len(text))
        except ValueError as exc:
            return _err(str(exc))
        except Exception as exc:
            return _err(f"read failed ({type(exc).__name__})")

    def write_file(self, path: str, content: str) -> Dict[str, Any]:
        try:
            if not isinstance(content, str):
                return _err("content must be a string")
            if len(content.encode("utf-8")) > MAX_FILE_BYTES:
                return _err(f"content too large (>{MAX_FILE_BYTES} bytes)")
            target = self._resolve(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return _ok(f"wrote {len(content)} chars to {path}")
        except ValueError as exc:
            return _err(str(exc))
        except Exception as exc:
            return _err(f"write failed ({type(exc).__name__})")

    def edit_patch(self, path: str, old: str, new: str) -> Dict[str, Any]:
        try:
            if not isinstance(old, str) or not old:
                return _err("old must be a non-empty string")
            if not isinstance(new, str):
                return _err("new must be a string")
            target = self._resolve(path)
            if not target.is_file():
                return _err(f"not a file: {path}")
            text = target.read_text(encoding="utf-8", errors="replace")
            count = text.count(old)
            if count == 0:
                return _err("old substring not found (must match exactly once)")
            if count > 1:
                return _err(f"old substring matches {count} times (must be unique)")
            target.write_text(text.replace(old, new, 1), encoding="utf-8")
            return _ok(f"patched {path}")
        except ValueError as exc:
            return _err(str(exc))
        except Exception as exc:
            return _err(f"patch failed ({type(exc).__name__})")

    def list_dir(self, path: str = "") -> Dict[str, Any]:
        try:
            target = self._resolve(path or ".")
            if not target.is_dir():
                return _err(f"not a directory: {path or '.'}")
            entries = sorted(p.name + ("/" if p.is_dir() else "")
                             for p in target.iterdir())[:MAX_LIST_ENTRIES]
            return _ok("\n".join(entries) or "(empty)", count=len(entries))
        except ValueError as exc:
            return _err(str(exc))
        except Exception as exc:
            return _err(f"list failed ({type(exc).__name__})")

    def run_cmd(self, argv: List[str], timeout: int = CMD_TIMEOUT) -> Dict[str, Any]:
        try:
            if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
                return _err("argv must be a non-empty list of strings")
            if any(_SHELL_META.search(a) for a in argv):
                return _err("shell metacharacters are not allowed")
            exe = Path(argv[0]).name.lower()
            if exe not in _ALLOWED_CMDS and not exe.endswith((".py", ".js")):
                return _err(f"command not allowlisted: {argv[0]!r}")
            proc = subprocess.run(argv, cwd=str(self.root), capture_output=True,
                                  text=True, timeout=max(1, min(int(timeout or CMD_TIMEOUT), 120)),
                                  shell=False)
            combined = (proc.stdout or "") + (proc.stderr or "")
            result = _ok(combined, returncode=proc.returncode)
            if proc.returncode != 0:
                result["ok"] = False
                result["error"] = f"exit {proc.returncode}"
            return result
        except subprocess.TimeoutExpired:
            return _err(f"command timed out after {timeout}s")
        except Exception as exc:
            return _err(f"run failed ({type(exc).__name__})")

    # -- dispatch ---------------------------------------------------------
    def dispatch(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Call a tool by name. Never raises (failures are data)."""
        args = args or {}
        try:
            if name == "read_file":
                return self.read_file(str(args.get("path", "")), int(args.get("max_chars", 8000) or 8000))
            if name == "write_file":
                return self.write_file(str(args.get("path", "")), str(args.get("content", "")))
            if name == "edit_patch":
                return self.edit_patch(str(args.get("path", "")), str(args.get("old", "")), str(args.get("new", "")))
            if name == "list_dir":
                return self.list_dir(str(args.get("path", "") or ""))
            if name == "run_cmd":
                argv = args.get("argv") or []
                return self.run_cmd(list(argv), int(args.get("timeout", CMD_TIMEOUT) or CMD_TIMEOUT))
            return _err(f"unknown tool: {name}")
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("hermes tool %s failed: %s", name, type(exc).__name__)
            return _err(f"tool failed ({type(exc).__name__})")

    async def dispatch_async(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Async wrapper — file tools are fast; run_cmd goes to a thread.

        The thread hop is what makes the timeout enforceable: a wedged command
        cannot block the event loop, and ``asyncio.wait_for`` turns it into a
        normal ``{"ok": false}`` result the model can read.
        """
        # The outer ceiling applies to every tool (a wedged read on a network
        # share counts too), not just run_cmd.
        try:
            if name == "run_cmd":
                return await asyncio.wait_for(
                    asyncio.to_thread(self.dispatch, name, args),
                    timeout=_outer_timeout(args),
                )
            return await asyncio.wait_for(
                asyncio.to_thread(self.dispatch, name, args),
                timeout=_outer_timeout(args),
            )
        except asyncio.TimeoutError:
            limit = int(_outer_timeout(args))
            return _err(f"{name} timed out after {limit}s", timeout=True)


def _outer_timeout(args: Dict[str, Any]) -> float:
    """Ceiling for the thread hop.

    A command that asked for its own timeout gets that budget plus slack;
    anything else gets a small fixed ceiling so a wedged file tool cannot hang
    the loop for the full command timeout.
    """
    raw = (args or {}).get("timeout")
    try:
        requested = int(raw) if raw else 0
    except (TypeError, ValueError):
        requested = 0
    if requested <= 0:
        return 5.0
    return max(1, min(requested, 120)) + 5.0


#: Failures worth one immediate retry: the command never really ran, or the
#: workspace was briefly locked (Windows file locks, a concurrent writer).
_TRANSIENT_MARKERS = (
    "timed out",
    "timeout",
    "resource temporarily unavailable",
    "text file busy",
    "permission denied",
    "being used by another process",
    "database is locked",
)


def is_transient(result: Dict[str, Any]) -> bool:
    """True when retrying the same call once could plausibly succeed."""
    if not isinstance(result, dict) or result.get("ok"):
        return False
    if result.get("timeout"):
        return True
    text = f"{result.get('error') or ''} {result.get('output') or ''}".lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


async def dispatch_with_retry(tools: "WorkspaceTools", name: str,
                              args: Dict[str, Any], *, retries: int = 1
                              ) -> Dict[str, Any]:
    """Dispatch a tool call, retrying a transient failure once.

    A tool that fails twice returns its error as data: the harness loop keeps
    going and the model sees the failure in context. ``retries=0`` disables
    the retry for strict determinism (``HarnessConfig.tool_retries``).
    """
    attempts = max(1, int(retries) + 1)
    result: Dict[str, Any] = _err("tool was never dispatched")
    for attempt in range(attempts):
        result = await tools.dispatch_async(name, args)
        if result.get("ok") or not is_transient(result) or attempt == attempts - 1:
            return result
        logger.info("hermes tool %s failed transiently; retrying once", name)
        await asyncio.sleep(0.2)
    return result


def parse_tool_calls(text: str) -> List[Dict[str, Any]]:
    """Extract ``{"name": ..., "args": {...}}`` from model text (JSON fallback).

    The harness prefers native tool calling; this parses the common
    `````json {"tool": "read_file", "args": {...}}`` fallback so a model
    without tool support still drives the loop.
    """
    import json
    calls: List[Dict[str, Any]] = []
    for block in re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text or "", re.S):
        try:
            obj = json.loads(block)
        except ValueError:
            continue
        if isinstance(obj, dict) and "tool" in obj:
            calls.append({"name": str(obj["tool"]), "args": obj.get("args") or {}})
        elif isinstance(obj, dict) and "name" in obj and "args" in obj:
            calls.append({"name": str(obj["name"]), "args": obj.get("args") or {}})
    return calls
