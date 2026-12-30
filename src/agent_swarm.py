"""Bounded swarm fan-out over the agent-team primitives (Track A9).

``run_team`` (``src.agent_team``) is a sequential pipeline over one shared,
accumulating brief; A8 parallelises only *adjacent* ``parallel_safe``
roles. A swarm is the other shape: independent assignments fanned out to
workers that do not depend on each other's output.

* Each worker gets the base task plus its own assignment (same role
  catalogue, same brief builder, same shared-memory notes as the team).
* At most ``max_parallel`` workers call the LLM at once (semaphore) —
  fan-out width is explicit, never "one task per worker all at once".
* One run-wide call budget caps total dispatches; workers that would
  exceed it stop with a single ``budget`` event instead of queueing
  paced calls nobody approved.
* A worker failing is data, not a stop: by default the swarm collects
  the failure and continues (``fail_fast=True`` cancels the rest).
  Results merge in *declaration* order regardless of completion order.
* Every dispatch still goes through the caller's ``call`` — the default
  task endpoint (key pool + ``llm_core`` pacing) or a Hermes lane
  (:func:`hermes_swarm_call` over ``HermesRouter.complete``, which picks
  one key, paces only it, and fails over per key). Concurrent workers
  therefore spread across keys as pacer reservations land instead of
  bursting one credential.

Events: ``start``, ``worker_start`` (as each worker acquires a slot),
``worker_done`` / ``worker_failed`` (completion order), optional
``budget``, then ``done`` with declaration-ordered ``results`` and
``failures``.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable, Dict, List, Optional

from src.agent_team import (
    Role,
    TeamCall,
    build_brief,
    persist_artifact,
    resolve_roles,
    retrieve_notes,
)

logger = logging.getLogger(__name__)

DEFAULT_MAX_PARALLEL = 2
HARD_MAX_PARALLEL = 4


@dataclass(frozen=True)
class SwarmWorker:
    """One fan-out assignment: a role, optionally narrowed to a sub-task."""

    key: str
    role: Role
    assignment: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"key": self.key, "role": self.role.key,
                "assignment": self.assignment}


def resolve_workers(specs) -> List[SwarmWorker]:
    """Resolve ``{role, assignment, key}`` dicts (or SwarmWorkers) to workers.

    Unknown roles raise ``ValueError`` (routes turn that into a 400).
    Missing keys are derived as ``<role>-<n>`` in declaration order.
    """
    roles_by_key = {r.key: r for r in resolve_roles(None)}
    out: List[SwarmWorker] = []
    for i, spec in enumerate(specs or []):
        if isinstance(spec, SwarmWorker):
            out.append(spec)
            continue
        spec = spec or {}
        role_key = str(spec.get("role") or "implementer").strip().lower()
        role = roles_by_key.get(role_key)
        if role is None:
            raise ValueError(f"unknown swarm role: {role_key!r}")
        key = str(spec.get("key") or f"{role.key}-{i + 1}").strip() or f"{role.key}-{i + 1}"
        out.append(SwarmWorker(key=key, role=role,
                               assignment=str(spec.get("assignment") or "").strip()))
    return out


class _BudgetExceeded(RuntimeError):
    pass


async def run_swarm(task: str, workers: List[SwarmWorker], call: Optional[TeamCall] = None,
                    *, call_for: Optional[Callable[[SwarmWorker], TeamCall]] = None,
                    run_id: Optional[str] = None, memory_store=None,
                    max_parallel: int = DEFAULT_MAX_PARALLEL,
                    max_calls: Optional[int] = None,
                    per_worker_timeout_s: Optional[float] = None,
                    fail_fast: bool = False) -> AsyncIterator[Dict[str, Any]]:
    """Fan out ``workers`` over ``task`` with bounded parallelism.

    Exactly one of ``call`` / ``call_for`` must be given. ``max_calls``
    defaults to one call per worker.
    """
    if call is None and call_for is None:
        yield {"type": "error", "message": "No LLM call configured for the swarm."}
        return
    run_id = run_id or f"swarm-{uuid.uuid4().hex[:8]}"
    if not (task or "").strip():
        yield {"type": "error", "message": "Task is empty."}
        return
    if not workers:
        yield {"type": "error", "message": "No workers selected."}
        return

    limit_parallel = max(1, min(HARD_MAX_PARALLEL, int(max_parallel or 1)))
    calls = {"used": 0,
             "limit": max(1, int(max_calls)) if max_calls else len(workers)}
    semaphore = asyncio.Semaphore(limit_parallel)
    notes = retrieve_notes(task, store=memory_store)
    brief = build_brief(task, [], notes)
    start_events: asyncio.Queue = asyncio.Queue()

    def system_for(worker: SwarmWorker) -> str:
        text = (f"{worker.role.system_prompt}\n\nProduce: {worker.role.artifact}. "
                "Keep it short and structured so results can be merged.")
        if worker.assignment:
            text += f"\n\nYour assignment: {worker.assignment}"
        return text

    async def invoke(worker: SwarmWorker, messages: List[Dict[str, str]]) -> str:
        # No await between check and increment: atomic under the event loop,
        # so concurrent workers cannot overshoot the shared budget.
        if calls["used"] >= calls["limit"]:
            raise _BudgetExceeded(f"call cap {calls['limit']} reached")
        calls["used"] += 1
        fn = call_for(worker) if call_for is not None else call
        if per_worker_timeout_s:
            return await asyncio.wait_for(fn(messages),
                                          timeout=float(per_worker_timeout_s))
        return await fn(messages)

    async def run_one(worker: SwarmWorker) -> Dict[str, Any]:
        async with semaphore:
            await start_events.put({
                "type": "worker_start", "run_id": run_id, "worker": worker.key,
                "role": worker.role.key,
                "assignment": worker.assignment[:200],
                "used": calls["used"], "limit": calls["limit"]})
            user = brief
            if worker.assignment:
                user += f"\n\nAssignment:\n{worker.assignment}"
            messages = [{"role": "system", "content": system_for(worker)},
                        {"role": "user", "content": user}]
            try:
                text = await invoke(worker, messages)
            except _BudgetExceeded:
                return {"worker": worker.key, "role": worker.role.key,
                        "status": "budget", "text": "", "message": ""}
            except asyncio.TimeoutError:
                return {"worker": worker.key, "role": worker.role.key,
                        "status": "failed", "text": "",
                        "message": f"Worker {worker.key} timed out after {per_worker_timeout_s}s."}
            except Exception as exc:  # never leak provider bodies/keys
                return {"worker": worker.key, "role": worker.role.key,
                        "status": "failed", "text": "",
                        "message": f"Worker {worker.key} failed ({type(exc).__name__})."}
            text = (text or "").strip()
            if not text:
                return {"worker": worker.key, "role": worker.role.key,
                        "status": "failed", "text": "",
                        "message": f"Worker {worker.key} produced no output."}
            persist_artifact(run_id, worker.key, text, store=memory_store)
            return {"worker": worker.key, "role": worker.role.key,
                    "status": "done", "text": text, "message": ""}

    yield {"type": "start", "run_id": run_id,
           "workers": [w.key for w in workers], "task": task.strip()[:500],
           "max_parallel": limit_parallel, "limit": calls["limit"],
           "fail_fast": bool(fail_fast)}

    tasks = {asyncio.create_task(run_one(w)): w for w in workers}
    by_key: Dict[str, Dict[str, Any]] = {}
    failures: List[Dict[str, Any]] = []
    budget_sent = False
    stopped = ""

    async def drain_starts() -> None:
        while not start_events.empty():
            yield await start_events.get()

    # Let the first wave acquire slots and announce themselves.
    await asyncio.sleep(0)
    async for ev in drain_starts():
        yield ev

    pending = set(tasks)
    while pending:
        done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        # Announce newly slotted workers before reporting completions.
        async for ev in drain_starts():
            yield ev
        for task_obj in sorted(done, key=lambda t: workers.index(tasks[t])):
            worker = tasks[task_obj]
            result = task_obj.result()
            by_key[worker.key] = result
            if result["status"] == "done":
                yield {"type": "worker_done", "run_id": run_id,
                       "worker": worker.key, "role": worker.role.key,
                       "text": result["text"], "chars": len(result["text"])}
            elif result["status"] == "budget":
                if not budget_sent:
                    budget_sent = True
                    stopped = "budget"
                    yield {"type": "budget", "run_id": run_id,
                           "used": calls["used"], "limit": calls["limit"],
                           "message": f"Call cap of {calls['limit']} reached; "
                                      "remaining workers were not dispatched."}
            else:
                failures.append({"worker": worker.key, "role": worker.role.key,
                                 "message": result["message"]})
                yield {"type": "worker_failed", "run_id": run_id,
                       "worker": worker.key, "role": worker.role.key,
                       "message": result["message"]}
                if fail_fast:
                    stopped = "worker_failed"
                    for remaining in pending:
                        remaining.cancel()
                    if pending:
                        await asyncio.gather(*pending, return_exceptions=True)
                    pending = set()
                    break

    results = [{"worker": w.key, "role": w.role.key,
                "text": by_key[w.key]["text"]}
               for w in workers
               if by_key.get(w.key, {}).get("status") == "done"]
    merged = "\n\n".join(f"## {r['worker']}\n{r['text']}" for r in results)
    yield {"type": "done", "run_id": run_id,
           "workers": [w.key for w in workers],
           "results": results, "failures": failures, "merged": merged,
           "calls": calls["used"], "limit": calls["limit"],
           "max_parallel": limit_parallel, "stopped": stopped or (
               "budget" if budget_sent else "")}


def hermes_swarm_call(router, *, group: str = "hermes-tier-c",
                      temperature: float = 0.4, max_tokens: int = 1200) -> TeamCall:
    """Shared swarm call over a HermesRouter lane (pick-then-pace per call)."""
    async def call(messages: List[Dict[str, str]]) -> str:
        return await router.complete(group, messages, temperature=temperature,
                                     max_tokens=max_tokens)
    return call
