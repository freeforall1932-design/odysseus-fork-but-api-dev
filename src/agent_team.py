"""In-app agent team (ChatDev-inspired, minimalist first) — Track A1–A8.

Roles (architect / implementer / reviewer) run inside Odysseus over one
shared brief. Reuses Council's multi-model plumbing where it fits — no
second LLM stack. The default LLM call is
``src.task_endpoint.task_llm_call_async`` so the key pool and the existing
fallback chain protect the team automatically.

* A1 — :class:`Role` catalogue (JSON-serialisable for the UI).
* A2 — :func:`run_team`: sequential runner over one shared brief.
  Events: ``role_start`` → ``role_done`` per role, then ``done``.
  Each role receives the task, the accumulated brief (prior artifacts,
  truncated deterministically) and its own instructions. No role sees
  another role's hidden reasoning. One role failing stops the run with a
  ``role_failed`` event (role key + safe message, never a key or raw body).
* A3 — shared memory on the existing RAG store (``MemoryVectorStore``):
  every artifact is persisted as ``team:<run_id>:<role>`` and the top-k
  prior team notes are retrieved as extra context. Degrades to "brief
  only" when the store is unhealthy — memory never blocks a run.
* A7 — reviewer REVISE loop: when the reviewer answers ``REVISE`` with
  concrete issues, those go back to the implementer for up to
  ``max_revisions`` extra rounds (default 2). A run-wide LLM call cap
  (``max_calls``, default 10) bounds the whole loop and is surfaced in the
  events the UI renders.
* A8 — parallel roles: roles marked ``parallel_safe`` run concurrently with
  ``asyncio.gather`` and their artifacts merge in declaration order. A
  ``role_start`` for every role in the batch is emitted before the first
  ``role_done``, so concurrency is observable on the stream.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

# call(messages) -> text. Injected for tests.
TeamCall = Callable[[List[Dict[str, str]]], Awaitable[str]]

MAX_BRIEF_CHARS = 12_000
MAX_ARTIFACT_CHARS = 6_000

# A7 — run-wide budget. Cheap provider pacing means one run must not queue
# dozens of dispatches: 3 roles + 2 revision rounds * 2 calls = 10.
DEFAULT_MAX_CALLS = 10
DEFAULT_MAX_REVISIONS = 2


@dataclass(frozen=True)
class Role:
    key: str
    label: str
    system_prompt: str
    artifact: str            # what this role must produce (structured)
    can_hand_off: bool = True
    parallel_safe: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"key": self.key, "label": self.label,
                "system_prompt": self.system_prompt, "artifact": self.artifact,
                "can_hand_off": self.can_hand_off, "parallel_safe": self.parallel_safe}


DEFAULT_ROLES: tuple = (
    Role("architect", "Architect",
         "You are the Architect. Plan the work before anyone builds it. "
         "Be concrete: name files, steps and risks.",
         "goal / steps / risks"),
    Role("implementer", "Implementer",
         "You are the Implementer. Turn the plan into the smallest correct change. "
         "Show the exact diff or code; do not redesign.",
         "change / diff / how to verify"),
    Role("reviewer", "Reviewer",
         "You are the Reviewer. Check the change against the goal. "
         "List concrete issues or approve. End with APPROVE or REVISE.",
         "verdict / issues / APPROVE|REVISE",
         parallel_safe=True),
)

ROLES_BY_KEY: Dict[str, Role] = {r.key: r for r in DEFAULT_ROLES}


class CallBudgetExceeded(RuntimeError):
    """Raised when a run would exceed its LLM call cap (A7)."""


def catalogue() -> List[Dict[str, Any]]:
    """JSON-serialisable role catalogue for the UI."""
    return [r.to_dict() for r in DEFAULT_ROLES]


def resolve_roles(keys: Optional[List[str]]) -> List[Role]:
    """Resolve role keys to Role objects (unknown keys dropped, order kept)."""
    if not keys:
        return list(DEFAULT_ROLES)
    out: List[Role] = []
    seen = set()
    for k in keys:
        role = ROLES_BY_KEY.get(str(k or "").strip().lower())
        if role is not None and role.key not in seen:
            out.append(role)
            seen.add(role.key)
    return out or list(DEFAULT_ROLES)


def _truncate(text: str, limit: int) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n…[truncated {len(text) - limit} chars]"


def build_brief(task: str, artifacts: List[Dict[str, str]],
                memory_notes: Optional[List[str]] = None) -> str:
    """Deterministic brief: task + prior artifacts + memory notes."""
    parts = [f"Task:\n{task.strip()}"]
    if memory_notes:
        parts.append("Prior team notes (from memory):\n" + "\n".join(
            f"- {_truncate(n, 800)}" for n in memory_notes[:5]))
    for art in artifacts:
        parts.append(f"[{art['role']}] ({art['artifact']}):\n{_truncate(art['text'], MAX_ARTIFACT_CHARS)}")
    return _truncate("\n\n".join(parts), MAX_BRIEF_CHARS)


def _msgs(system: str, user: str) -> List[Dict[str, str]]:
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


# ---------------------------------------------------------------------------
# A7 — reviewer verdict parsing
# ---------------------------------------------------------------------------

_VERDICT_RE = re.compile(r"\b(APPROVE|REVISE|REJECT)\b", re.IGNORECASE)


def parse_verdict(text: str) -> str:
    """Return ``APPROVE`` / ``REVISE`` / ``REJECT`` / ``""``.

    The reviewer is told to end with the verdict; the *last* standalone token
    wins so a reviewer quoting the instruction ("… end with APPROVE or
    REVISE") is not mistaken for an approval.
    """
    body = text or ""
    hits = _VERDICT_RE.findall(body)
    if not hits:
        return ""
    verdict = hits[-1].upper()
    return "REJECT" if verdict == "REJECT" else verdict


def needs_revision(text: str) -> bool:
    """True when the reviewer asked for changes (``REVISE``/``REJECT``)."""
    return parse_verdict(text) in {"REVISE", "REJECT"}


def revision_brief(base_brief: str, review_text: str, round_no: int) -> str:
    """Brief for a re-run of the implementer after a REVISE verdict (A7)."""
    return (f"{base_brief}\n\n"
            f"[reviewer] revision round {round_no} — fix exactly these issues:\n"
            f"{_truncate(review_text, MAX_ARTIFACT_CHARS)}\n\n"
            "Return the full revised change (not a description of it).")


# ---------------------------------------------------------------------------
# A3 — shared memory (degrades to brief-only, never blocks)
# ---------------------------------------------------------------------------

def _memory_store():
    try:
        from src.memory_vector import MemoryVectorStore
        from src.constants import DATA_DIR
        return MemoryVectorStore(str(DATA_DIR))
    except Exception:
        return None


def persist_artifact(run_id: str, role_key: str, text: str, store=None) -> bool:
    """Persist one artifact as ``team:<run_id>:<role>``. Never raises."""
    try:
        active = store if store is not None else _memory_store()
        if active is None or not getattr(active, "healthy", False):
            return False
        active.add(f"team:{run_id}:{role_key}", _truncate(text, MAX_ARTIFACT_CHARS))
        return True
    except Exception as exc:
        logger.warning("agent team memory persist failed (%s)", type(exc).__name__)
        return False


def retrieve_notes(task: str, k: int = 3, store=None) -> List[str]:
    """Top-k prior team notes for the task. Never raises."""
    try:
        active = store if store is not None else _memory_store()
        if active is None or not getattr(active, "healthy", False):
            return []
        hits = active.search(task, k=k) or []
        return [str(h.get("memory_id", "")) for h in hits if h.get("memory_id")]
    except Exception as exc:
        logger.warning("agent team memory retrieve failed (%s)", type(exc).__name__)
        return []


# ---------------------------------------------------------------------------
# A2 / A7 / A8 — runner
# ---------------------------------------------------------------------------

async def run_team(task: str, roles: List[Role], call: TeamCall,
                   *, run_id: Optional[str] = None,
                   memory_store=None, temperature: float = 0.4,
                   max_tokens: int = 1200,
                   max_calls: int = DEFAULT_MAX_CALLS,
                   max_revisions: int = DEFAULT_MAX_REVISIONS) -> AsyncIterator[Dict[str, Any]]:
    """Run roles over one shared brief.

    Sequential by default; roles with ``parallel_safe`` that sit next to each
    other in the declaration order run concurrently (A8). A reviewer can send
    work back to the implementer for up to ``max_revisions`` rounds (A7).

    Yields: ``start``, ``role_start``/``role_done`` per role, optional
    ``revision`` / ``budget``, then ``done`` — or ``role_failed`` (then
    stops) / ``error``.
    """
    run_id = run_id or f"run-{uuid.uuid4().hex[:8]}"
    if not (task or "").strip():
        yield {"type": "error", "message": "Task is empty."}
        return
    if not roles:
        yield {"type": "error", "message": "No roles selected."}
        return

    calls = {"used": 0, "limit": max(1, int(max_calls))}

    async def invoke(messages: List[Dict[str, str]]) -> str:
        if calls["used"] >= calls["limit"]:
            raise CallBudgetExceeded(f"call cap {calls['limit']} reached")
        calls["used"] += 1
        return await call(messages)

    yield {"type": "start", "run_id": run_id,
           "roles": [r.key for r in roles], "task": task.strip()[:500],
           "max_calls": calls["limit"], "max_revisions": max(1, int(max_revisions))}
    artifacts: List[Dict[str, str]] = []
    notes = retrieve_notes(task, store=memory_store)
    if notes:
        yield {"type": "memory", "run_id": run_id, "notes": notes}

    implementer = ROLES_BY_KEY.get("implementer")
    reviewer = ROLES_BY_KEY.get("reviewer")
    revision_round = 0
    budget_note_sent = False
    stopped_reason = ""

    def system_for(role: Role) -> str:
        return (f"{role.system_prompt}\n\nProduce: {role.artifact}. "
                "Keep it short and structured so the next role can consume it.")

    def record(role: Role, text: str) -> None:
        artifacts.append({"role": role.key, "artifact": role.artifact, "text": text})
        persist_artifact(run_id, role.key, text, store=memory_store)

    async def run_one(role: Role, brief: str) -> Dict[str, Any]:
        """Run a single role; returns a ``role_done``/``role_failed`` event."""
        try:
            text = await invoke(_msgs(system_for(role), brief))
        except CallBudgetExceeded as exc:
            return {"type": "budget", "run_id": run_id, "role": role.key,
                    "used": calls["used"], "limit": calls["limit"],
                    "message": f"Call cap of {calls['limit']} reached; stopping after {role.label}."}
        except Exception as exc:
            return {"type": "role_failed", "run_id": run_id, "role": role.key,
                    "message": f"Role {role.label} failed ({type(exc).__name__})."}
        text = (text or "").strip()
        if not text:
            return {"type": "role_failed", "run_id": run_id, "role": role.key,
                    "message": f"Role {role.label} produced no output."}
        return {"type": "role_done", "run_id": run_id, "role": role.key,
                "label": role.label, "text": text, "chars": len(text)}

    def start_event(role: Role, brief: str, **extra) -> Dict[str, Any]:
        event = {"type": "role_start", "run_id": run_id, "role": role.key,
                 "label": role.label, "brief_chars": len(brief),
                 "used": calls["used"], "limit": calls["limit"]}
        event.update(extra)
        return event

    i = 0
    while i < len(roles):
        role = roles[i]
        # Group consecutive parallel-safe roles into one batch (A8).
        batch = [role]
        j = i + 1
        if role.parallel_safe:
            while j < len(roles) and roles[j].parallel_safe:
                batch.append(roles[j])
                j += 1
        brief = build_brief(task, artifacts, notes)

        if len(batch) == 1:
            yield start_event(role, brief)
            event = await run_one(role, brief)
            events: List[Dict[str, Any]] = [event]
        else:
            # A8 — every role in the batch starts before the first finishes,
            # and results merge in declaration order.
            for r in batch:
                yield start_event(r, brief)
            events = list(await asyncio.gather(*(run_one(r, brief) for r in batch)))

        for event in events:
            if event["type"] == "budget":
                budget_note_sent = True
                yield event
                # Budget is a hard stop: emit what we have and finish.
                merged = "\n\n".join(f"## {a['role']}\n{a['text']}" for a in artifacts)
                yield {"type": "done", "run_id": run_id,
                       "roles": [r.key for r in roles], "artifacts": artifacts,
                       "merged": merged, "calls": calls["used"], "limit": calls["limit"],
                       "stopped": "budget"}
                return
            if event["type"] == "role_failed":
                yield event
                return
            role_obj = ROLES_BY_KEY.get(event["role"])
            if role_obj is not None:
                record(role_obj, event["text"])
            yield event

        i = j

        # A7 — reviewer asked for changes: re-run the implementer, then re-review.
        reviewer_ran = any(ev.get("role") == "reviewer" and ev.get("type") == "role_done"
                           for ev in events)
        if not reviewer_ran or reviewer is None or implementer is None:
            continue
        review_text = next(ev["text"] for ev in events
                           if ev.get("role") == "reviewer" and ev.get("type") == "role_done")
        if not needs_revision(review_text):
            continue
        while revision_round < max(1, int(max_revisions)):
            if calls["used"] >= calls["limit"]:
                stopped_reason = "budget"
                if not budget_note_sent:
                    budget_note_sent = True
                    yield {"type": "budget", "run_id": run_id, "role": "reviewer",
                           "used": calls["used"], "limit": calls["limit"],
                           "message": f"Call cap of {calls['limit']} reached; "
                                      f"keeping the reviewer's verdict."}
                break
            revision_round += 1
            yield {"type": "revision", "run_id": run_id, "round": revision_round,
                   "max_rounds": max(1, int(max_revisions)),
                   "used": calls["used"], "limit": calls["limit"]}
            base = build_brief(task, artifacts, notes)
            impl_brief = revision_brief(base, review_text, revision_round)
            yield start_event(implementer, impl_brief, revision=revision_round)
            impl_event = await run_one(implementer, impl_brief)
            if impl_event["type"] != "role_done":
                yield impl_event
                return
            record(implementer, impl_event["text"])
            impl_event["revision"] = revision_round
            yield impl_event

            if calls["used"] >= calls["limit"]:
                stopped_reason = "budget"
                if not budget_note_sent:
                    budget_note_sent = True
                    yield {"type": "budget", "run_id": run_id, "role": "reviewer",
                           "used": calls["used"], "limit": calls["limit"],
                           "message": f"Call cap of {calls['limit']} reached; "
                                      f"revision {revision_round} is unreviewed."}
                break

            review_brief = build_brief(task, artifacts, notes)
            yield start_event(reviewer, review_brief, revision=revision_round)
            review_event = await run_one(reviewer, review_brief)
            if review_event["type"] != "role_done":
                yield review_event
                return
            record(reviewer, review_event["text"])
            review_event["revision"] = revision_round
            review_event["verdict"] = parse_verdict(review_event["text"])
            yield review_event
            review_text = review_event["text"]
            if not needs_revision(review_text):
                break
        else:
            if revision_round >= max(1, int(max_revisions)):
                stopped_reason = stopped_reason or "revisions"

    merged = "\n\n".join(f"## {a['role']}\n{a['text']}" for a in artifacts)
    final_verdict = ""
    for art in reversed(artifacts):
        if art["role"] == "reviewer":
            final_verdict = parse_verdict(art["text"])
            break
    yield {"type": "done", "run_id": run_id, "roles": [r.key for r in roles],
           "artifacts": artifacts, "merged": merged,
           "calls": calls["used"], "limit": calls["limit"],
           "revisions": revision_round, "verdict": final_verdict,
           "stopped": stopped_reason}


def default_team_call(owner: Optional[str] = None) -> TeamCall:
    """Default call: the shared task endpoint (key pool + fallbacks)."""
    from src.task_endpoint import task_llm_call_async

    async def call(messages: List[Dict[str, str]]) -> str:
        return await task_llm_call_async(messages, owner=owner,
                                         temperature=0.4, max_tokens=1200)
    return call
