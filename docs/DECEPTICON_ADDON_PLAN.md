# Decepticon add-on: prototype plan

**Status:** plan only, no code. Written 2026-12-14 after the user's decision: the two Decepticon
connection points (**A** = point it at our paced gateway, **B** = register its MCP server) are a
**separate add-on product**, not an Odysseus feature. Main-track work (Track E) continues in
parallel; this is built when approved.

**So what is the add-on?** A small, self-contained distribution that lets a *separately installed*
Decepticon stack borrow two things from an Odysseus install without either one owning the other:

- **A — the paced doorway.** Decepticon's agents talk to models through its LiteLLM gateway
  (`DECEPTICON_LLM__PROXY_URL`). We point that at an Odysseus **gateway endpoint** so every
  Decepticon request inherits our pacer, tiers and `:free` daily caps instead of bursting
  NVIDIA/OpenRouter keys directly.
- **B — the MCP bridge.** Odysseus *optionally* registers `decepticon mcp serve` as an MCP server
  (`mcp__decepticon__*`) so a normal Odysseus chat can ask the red-team stack for something and
  get a tool result back, with approval gating.

Neither direction is an in-app Decepticon rebuild. Nothing of Decepticon's 16 agents, its C2,
BloodHound or Kali sandbox is ported into Odysseus.

---

## 0. Hard boundary (read first)

| Rule | Why |
|---|---|
| **Never co-locate.** Decepticon runs on its own host / VM / Docker network, never on the host that holds the user's API keys. | It is offensive tooling with a C2 server; a compromise must not reach `.env`. |
| **Keys stay on the Odysseus side.** The add-on never ships, copies or proxies provider keys to Decepticon; Decepticon only ever sees the gateway URL + a scoped gateway key. | One key store, one revocation point. |
| **Authorization gate.** B is admin-only, **off by default**, and behind the existing approval flow (`src/tool_approvals.py`); `destructiveHint` tools need an explicit per-call approval. | Offensive actions require an explicit yes. |
| **No network it does not own.** The docs and the add-on's own README repeat Decepticon's disclaimer. | Legal / ToS. |
| **No change to Odysseus defaults.** If the add-on is uninstalled, Odysseus behaves exactly as before (no new server row, no new route). | Add-on, not feature. |

This document is the *what* and the *order*; it deliberately names no implementation files in
Odysseus until a phase is approved.

---

## 1. Two shapes, one add-on

The add-on has two installable parts that share a README and a manifest:

- `gateway-bridge` — configured on the **Odysseus** side (it exposes the paced OpenAI-compatible
  endpoint + a scoped key) and on the **Decepticon** side (one env var).
- `mcp-bridge` — configured only on the **Odysseus** side (one MCP server row).

A user may install either or both. `A` alone is the common case: it needs no Decepticon change and
immediately stops its agents from burning provider quotas.

```
Decepticon host (isolated)                      Odysseus host (keys live here)
┌──────────────────────────┐   HTTP, one key    ┌───────────────────────────────┐
│ 16 agents ── LiteLLM ────┼───────────────────▶│ paced gateway (OpenAI-compat) │──▶ NVIDIA / OpenRouter
│ DECEPTICON_LLM__PROXY_URL│                    │ pacer · tiers · :free caps    │
└──────────────────────────┘                    │                               │
┌──────────────────────────┐   MCP over stdio   │ MCP manager (opt-in server)   │
│ decepticon mcp serve ────┼─── (run on Ody    │ mcp__decepticon__* + approval │
└──────────────────────────┘    host, not DC?)  └───────────────────────────────┘
```

> **Open question for Phase 0:** `decepticon mcp serve` is a command that talks to a running
> Decepticon stack over its management API. If so, the MCP server should run **on the Decepticon
> host** and Odysseus should register it as an **SSE/HTTP** MCP server (the manager already
> supports both `_connect_stdio` and `_connect_sse`), not spawn it locally. That keeps the
> offensive runtime off the key host. Confirm from Decepticon's source before Phase 2.

---

## 2. Phase 0 — feasibility spike (S, no deliverable code)

Answer these before building anything; each is a 10-minute check in the Decepticon repo, recorded
in this file:

1. Does `decepticon onboard` (or the env) accept a **custom OpenAI-compatible base URL** for
   `DECEPTICON_LLM__PROXY_URL`, i.e. `http://<odysseus-host>:4000/v1` with a bearer key? Its own
   gateway is LiteLLM, so a LiteLLM proxy URL should be accepted as-is — verify the default model
   names it sends and whether they must exist in our gateway's `model_list`.
2. Does its gateway **retry on 429**? If it does, no matter what we pace the *upstream* still
   gets a burst on retry — we need to know whether to set its retry count to 0 (we already set
   `num_retries=0` on `:free` in our own router for exactly this reason).
3. Does `decepticon mcp serve` speak **stdio** (run locally) or **http/sse** (run on the
   Decepticon host)? Determines whether B is a stdio row or an SSE row.
4. Does it send a **model name per specialist** (eco/max/test tiers)? If yes, our gateway's
   `model_list` needs those names mapped to our Tier A/B/C groups.
5. Is there an **auto-detected `:free` model** it would pick? We must not let it choose a paid
   model by accident — the gateway only offers what we list.

**Exit criterion:** a table of the five answers in this doc. If (1) fails, A is dropped and only
B survives; if (3) is stdio-only, B is re-scoped to "run on the Decepticon host and expose SSE".

---

## 3. Phase 1 — the paced doorway (A)

### What exists already

- `src/hermes_router.py::serve_gateway(host, port)` starts a LiteLLM proxy from the auto-filled
  config on `0.0.0.0:4000` — the process the add-on points Decepticon at.
- The pacer, tiers, PII scrubber and `:free` caps are **in-process** in the `HermesRouter`; the
  proxy path uses the same `hermes_models.autofill_from_env()` config, so the `:free` models and
  their `rpm`/`rpd` reach the proxy. What is **not** yet on the proxy path is our Python pacer's
  min-interval + `max_parallel=1` (LiteLLM's `rpm` is a routing weight unless
  `optional_pre_call_checks=["enforce_model_rate_limits"]` — see `docs/LITELLM_PIN_RESEARCH.md`).
  → **Phase 1 work:** put `PRECALL_CHECKS` into `gateway_config()`'s `litellm_settings` so the
  proxy refuses like the in-process router does, and add a `config` test.

### Work

1. **`litellm_settings: {pre_call_checks: ["enforce_model_rate_limits"]}`** in `gateway_config`
   (a few lines in `src/hermes_router.py`), plus the per-deployment `rpm`/`rpd` that already come
   from `autofill_from_env`. Test asserts the generated config carries both.
2. **A dedicated gateway key** (`LITELLM_MASTER_KEY` is already in `gateway_config`). The add-on's
   install step generates it and writes it only to the Decepticon host's env; Odysseus never
   logs it. One key = one revocation point.
3. **A generated `decepticon.env` fragment** the add-on writes, not hand-edited:
   ```
   DECEPTICON_LLM__PROXY_URL=http://<odysseus-host>:4000/v1
   DECEPTICON_LLM__PROXY_API_KEY=<scoped gateway key>
   ```
   Produced by a small helper in the add-on (or a `--print-decepticon-env` flag on the existing
   gateway starter) so the user copies one block and is done — zero-manual-setup rule.
4. **Model-name mapping** (from Phase 0 Q1/Q4): the gateway lists exactly the tier models the
   add-on publishes; anything Decepticon asks for that is not listed returns a clear 400 rather
   than silently falling back to a paid model.

**Verification:** start the gateway locally, `curl /v1/models`, one completion through a `:free`
model, then a second completion fast enough to prove the pacer holds the second (same test shape
as `tests/test_llm_pacing.py`). No Decepticon install needed for Phase 1.

---

## 4. Phase 2 — the MCP bridge (B)

### What exists already

- `src/mcp_manager.py`: stdio + SSE servers, tool annotations, dispatch policy, reconnect,
  per-call timeouts (Track E5: `ODYSSEUS_MCP_CALL_TIMEOUT_S` now bounds non-browser servers and
  tags `mcp_timeout`).
- `routes/mcp/mcp_routes.py`: add/patch/delete server rows, per-server tool enable/disable.
- `src/tool_approvals.py`: exact-approval flow for destructive tools.

### Work

1. **An add-on-provided server preset**, not a hard-coded Odysseus row: a small JSON file in the
   add-on that the user imports (or that `POST /api/mcp/servers` accepts as a preset) describing
   `decepticon` (`command: decepticon mcp serve` for stdio, or `url: http://<dc-host>:<port>/sse`
   for SSE), `enabled: false`, `approval_required: true`.
2. **Default-off + admin-only** — the preset must not auto-connect; an admin turns it on.
3. **Read-only tools pre-approved, everything else asks** — use the MCP `readOnlyHint` annotation
   when present; anything with `destructiveHint` or no annotation goes through the approval flow.
4. **Failure is data**: Decepticon's tools inherit E5's timeout + `mcp_timeout` tagging so a hung
   red-team tool cannot wedge a chat.
5. **Audit line**: every `mcp__decepticon__*` dispatch gets a clear log entry (server, tool,
   decision) — this is offensive tooling, the log is part of the safety story.

**Verification:** a fake stdio MCP server in tests exposing one read-only and one destructive tool;
assert the read-only call runs, the destructive one requires approval, and a hanging call times out
with `mcp_timeout` without killing the turn. No real Decepticon needed.

---

## 5. Phase 3 — packaging the add-on (S)

- **Where it lives:** outside `src/` and `routes/` — a `decepticon-addon/` folder next to
  `hermes-lite-harness/` (the flat, standalone twin already establishes the precedent of a
  self-contained unit that is verified by its own script and does not import the app).
- **Contents:** `README.md` (the two-bridge install, the mandatory isolation note, the disclaimer),
  the generated `decepticon.env` helper, the MCP preset JSON, and a `verify_addon.py` that checks
  the gateway answers `/v1/models` and the preset parses — same style as `verify_harness.py`.
- **Not in the Odysseus installer, not on by default.** Installing Odysseus does not install the
  add-on; uninstalling the add-on leaves no residue (no row, no route, no env default).

---

## 6. What is explicitly *not* in this add-on

- No port of Decepticon's agents, kill-chain phases, C2, BloodHound or attack graph.
- No automatic approval of any Decepticon tool.
- No provider key ever leaves the Odysseus host.
- No "just install Decepticon for me" step: the add-on assumes a Decepticon stack the user already
  runs, and only wires the two bridges.
- Nothing in Track A–E (orchestrator, council, pacing, harness) depends on this add-on.

---

## 7. Order of work, and where it sits relative to the main track

| Step | Size | Depends on | Blocks main track? |
|---|---|---|---|
| Phase 0 — answer the 5 questions | XS | Decepticon repo read | No |
| Phase 1 — gateway `pre_call_checks` + env helper + `verify_addon.py` | S | Phase 0 Q1/Q2/Q4 | No |
| Phase 2 — MCP preset + approval gating + fake-server tests | S | Phase 0 Q3 | No |
| Phase 3 — packaging + README | XS | Phases 1–2 | No |

Main track continues meanwhile: Track E (E3 council fanout + "Build my council", E6
`hermes_doctor.py` + pip-audit fix) is independent of every phase above.
