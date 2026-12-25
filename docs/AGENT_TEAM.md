# In-app agent team (ChatDev-inspired, minimalist first)

Roles — **architect** (plan), **implementer** (change), **reviewer**
(verdict) — run inside Odysseus over one shared brief. No second LLM stack:
the default call is `src.task_endpoint.task_llm_call_async`, so the key
pool and fallback chain protect the team automatically. Reuses Council's
multi-model plumbing where it fits.

## Role contracts

| Role | System prompt | Artifact |
|---|---|---|
| Architect | Plan before anyone builds; name files, steps, risks. | goal / steps / risks |
| Implementer | Smallest correct change; show the exact diff. | change / diff / how to verify |
| Reviewer | Check against the goal; list issues or approve. | verdict / issues / APPROVE\|REVISE |

Prompts ask for short structured artifacts, not free prose, so the next
role can consume them. The catalogue is JSON-serialisable
(`GET /api/team/roles`).

## Runner

`src/agent_team.py::run_team(task, roles, call)` — async generator:
`role_start` → `role_done` per role, then `done` with the merged result.
Each role receives the task, the accumulated brief (prior artifacts,
truncated deterministically to 12k chars) and its own instructions. No
role sees another role's hidden reasoning. One role failing stops the run
with `role_failed` (role key + safe message, never a key or raw body).

### Reviewer loop (A7)

The reviewer must end its artifact with `APPROVE` or `REVISE` (the last
standalone token wins, so a reviewer quoting the instruction is not
mistaken for an approval — `parse_verdict()`). On `REVISE` (or `REJECT`)
the issues go back to the implementer as a `revision_brief()` and the
reviewer re-reviews, for up to `max_revisions` rounds (default **2**).
Events: `revision` (round / max_rounds) before each round, plus
`revision` + `verdict` stamped on the implementer/reviewer events.

A run-wide **call cap** (`max_calls`, default **10**, max 40) bounds the
whole loop — 3 roles plus 2 revision rounds × 2 calls. When the cap is
hit the runner emits `budget` and finishes with whatever the team
produced: `done.stopped = "budget"`. Revisions exhausted without an
approval sets `done.stopped = "revisions"`; a clean finish is `""`.
`done` always carries `calls`, `limit`, `revisions` and the final
`verdict`, and the Team tab shows them as one line under the run.

### Parallel roles (A8)

Roles marked `parallel_safe` (the reviewer ships that way, so two
independent reviewers can be declared) run concurrently inside one
`asyncio.gather` batch. All `role_start` events for the batch are emitted
before the first `role_done`, results merge in declaration order, and a
failure in any member still stops the run with `role_failed`. Keep
`max_parallel_requests: 1` per key: parallelism here is about wall-clock
overlap across *different* keys/tiers, not about hammering one endpoint.

## Shared memory (existing RAG)

Every artifact is written to `MemoryVectorStore` as
`team:<run_id>:<role>` and the top-k prior team notes are retrieved as
extra context. When the vector store is unhealthy (no ChromaDB) the team
degrades to "brief only" — memory never blocks or fails a run.

## API

- `POST /api/team/run` — SSE stream, admin-gated, owner from session.
  Body: `{"task": ..., "roles": [...], "max_calls": 10, "max_revisions": 2}`.
  Persists `AgentTeamRun` + `AgentTeamStep` (`core/database.py`).
- `GET /api/team/runs`, `GET /api/team/runs/{id}` — history (owner scoped).
- `GET /api/team/roles` — catalogue for the UI (Team tab in providerHub).

## Cost per run

3 roles × ~1.2k output tokens + brief growth ≈ 4–6k tokens; a full two-round
revision adds ~4 more calls, so the cap keeps a bad run under **10**
dispatches (≈16s of NVIDIA pacing, no `:free` quota burn). Pacing
(`src/hermes_pacer.py`) keeps the team inside NVIDIA 38 RPM / `:free`
18 RPM; the daily `:free` cap fails over to the next tier instead of 429.

## Failure behaviour

| Situation | What the user sees |
|---|---|
| A role raises | `role_failed` with the role key and `Role X failed (ErrorType).` — never a key or raw upstream body. |
| A role returns nothing | `role_failed` — `"produced no output"`. |
| Call cap reached | `budget` + a finished run marked `stopped: "budget"`. |
| Rounds exhausted | run finishes, `stopped: "revisions"`, `verdict: "REVISE"`. |
| Memory store down | run completes normally; artifacts are simply not persisted. |

## Test

```bash
python -m pytest tests/test_agent_team.py tests/test_provider_hub_chatbox_js.py -q
```
