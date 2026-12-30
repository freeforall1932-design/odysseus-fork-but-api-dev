# Hermes Lite harness — paced multi-API orchestrator

Odysseus ships a lightweight, self-hosted agent harness powered by
**LiteLLM** (`litellm.Router` embedded in-process, with optional
OpenAI-compatible local gateway mode). It orchestrates multi-step
tool-calling loops **without triggering upstream `HTTP 429` rate limits or
burning daily free-tier request quotas** — the failure mode that made the
Hermes app unusable (RPM storms, failing tools/requests/MCP).

> **Auto-fill:** put `NVIDIA_API_KEY` / `OPENROUTER_API_KEY` in `.env` and
> the harness builds its router on boot. No manual YAML, no per-model
> setup. If the task can be completed automatically, it is.

## Runtime

- **Windows 11, Python 3.11+** — for the full dependency set use **Python
  3.11.5+** (or 3.12): `soupsieve>=4.0.0` (the Soup Sieve advisory floor in
  `requirements.txt`) requires 3.11.5+. All inference goes through external
  APIs; no local multi-billion-parameter weights on the 4 GB RTX 3050 Ti GPU.
- **Zero-touch first run:** `python scripts/hermes_doctor.py` prints masked
  key presence, the litellm version vs the security pin, the pacing the app
  will apply, the live NIM slug check (skippable with `--offline`), environment
  health, and the one exact next command. Exit code 0 = ready, 1 = blocking.
  `--json` gives the same result machine-readable (Track E6).
- **Security pin:** `litellm>=1.114.2` (the pinned/tested floor). Never the compromised 2026-03-24
  releases `1.82.7`/`1.82.8`, and not the mandated `1.82.9` floor either —
  it still admits 20 published litellm advisories (4 critical). The earlier
  `1.100.4` floor still admitted GHSA-237m-2qxv-ww7c (fixed in 1.101.0);
  `LITELLM_MIN_SAFE_VERSION`
  and `tests/test_litellm_pin_advisories.py` enforce the-floor-once-more. Keys load strictly from
  `.env` (`python-dotenv`).

## Hard limits (non-negotiable)

| Pool | Base URL & prefix | Limit | Harness enforcement |
|---|---|---|---|
| **NVIDIA NIM** (`build.nvidia.com`) | `https://integrate.api.nvidia.com/v1` (`nvidia_nim/<id>`) | ~40 RPM/key; dev/eval only; may log/train | `rpm: 38`, `max_parallel_requests: 1`, pacer ≥ 1.60s/key. `NVIDIA_API_KEY` + `NVIDIA_API_KEY_2..N` round-robin. |
| **OpenRouter `:free`** | `https://openrouter.ai/api/v1` (`openrouter/<id>`) | 20 RPM; 50/day (< $10) or 1,000/day (≥ $10). Failed/429 count. | `rpm: 18`, `max_parallel_requests: 1`, pacer ≥ 3.40s, **`num_retries: 0`** so a 429 never burns quota. Daily-cap refusal *before* dispatch → fail over. |

**Privacy guardrail:** never send unredacted personal data/credentials to
free endpoints (both may log/train). The pre-dispatch regex PII scrubber
(`src/hermes_pii.py`, on by default for `:free`) redacts API keys, tokens,
emails, cards and SSNs before every call. Disable with `HERMES_PII_SCRUB=0`
only for trusted paid endpoints.

## Verified tiers (1M context)

**Tier A — coding / finance / complex reasoning:** `moonshotai/kimi-k3.1-pro`
→ `nvidia/nemotron-3-ultra-550b-a55b` (strict JSON off) → `nvidia/nemotron-3-ultra:free`

**Tier B — vision / charts / document audits:** `thinkingmachines/inkling-2-small`
→ `nvidia/nemotron-3.5-super-vl-120b-a12b` → `nvidia/nemotron-3.5-super-vl:free`

**Tier C — fast tool-calling / structured JSON / subagent routing:**
`thinkingmachines/inkling-2-mini` → `minimaxai/minimax-m3.1-flash` →
`z-ai/glm-5-3-flash` → `poolside/laguna-xs-2.1` (262K) →
`nvidia/nemotron-3.5-lightning-30b-a3b` → `nvidia/nemotron-3.5-lightning:free`

**Excluded (never configured):** Mistral Large 4, `flux-3-image-klein`,
`nemotron-3.5-parse`, `parakeet-tdt-0.6b`, `google/gemma-4-*:free`.

NIM namespaces drift — the router validates slugs against live
`/v1/models` on startup and warns (never silently drops).

## Architecture (in Odysseus)

| Module | Role |
|---|---|
| `src/hermes_pacer.py` | Monotonic token-bucket / min-interval limiter per key (thread + async safe). |
| `src/hermes_models.py` | Tiers, auto-fill from `.env`, LiteLLM deployments + Odysseus candidates, slug validation. |
| `src/hermes_router.py` | `litellm.Router` + pre-call pacer + slug validator + PII hook; degrades to `llm_core`. Optional gateway on `0.0.0.0:4000`. |
| `src/hermes_pii.py` | Regex PII scrubber (no NER download). |
| `src/llm_pacing.py` | App-path pacing: applies the same pacer to `llm_core` chat/agent dispatches for published-limit hosts (Track E2). |
| `src/hermes_tools.py` | Sandboxed `read_file` / `write_file` / `edit_patch` / `run_cmd` / `list_dir` (workspace-confined, `shell=False`). |
| `src/hermes_harness.py` | ReAct loop: `max_parallel_subagents=1`, rolling state, compaction, step caps. Tool failures are data. |
| `src/agent_team.py` | Architect / implementer / reviewer over one shared brief (see `docs/AGENT_TEAM.md`). |
| `routes/hermes_routes.py` | `GET /api/hermes/status`, `POST /api/hermes/autofill`, `POST /api/hermes/run` (SSE), `POST /api/hermes/complete`. |
| `routes/team_routes.py` | `POST /api/team/run` (SSE), `GET /api/team/runs`, `GET /api/team/roles`. |
| `config/hermes_models.yaml` | Deployment groups, rpm caps, cooldowns, fallback chains (generated; edit `.env`). |

Standalone twin: `hermes-lite-harness/` (Windows-ready, flat imports). It is
**generated** by `python scripts/sync_hermes_standalone.py` from the modules
above — never edit the copies — and `scripts/sync_hermes_standalone.py --check`
(run by `tests/test_hermes_standalone_twin.py`) fails the suite if the two
drift. Odysseus-only helpers get shims there: `tls_compat.py` honours
`LLM_CA_BUNDLE` / `LLM_INSECURE_SKIP_VERIFY`, and `llm_core_compat.py` turns
the app's degraded fallback into a clear "install litellm" error.

## Verified live path (not just the degraded one)

`tests/test_hermes_router_e2e.py` boots a local OpenAI-compatible stub and
drives the **real** `litellm.Router` through it (skipped when litellm is
missing or below the pin). It asserts three things:

1. a completion returns through `litellm.Router` (`degraded is False`);
2. a `429` surfaces instead of being retried — exactly two dispatches, so
   `num_retries=0` really does protect the `:free` daily cap;
3. the pacer waited ≥ 1.60 s before the second dispatch (NVIDIA minimum
   interval), i.e. pacing is applied per provider, not per group name.

Pacing is decided from each deployment's `api_base`, so the OpenRouter `:free`
deployments get 3.40 s / 18 RPM / daily-cap refusal while NIM keys get
1.60 s / 38 RPM. Every key behind a routing group is paced, because LiteLLM's
`simple-shuffle` may pick any of them.

Reproduce by hand:

```bash
python /tmp/stub/stub_openai.py            # any OpenAI-compatible endpoint
NVIDIA_API_KEY=nvapi-stub .venv/bin/python -m pytest tests/test_hermes_router_e2e.py -q
```

## Council (Felix / PewDiePie-style)

The existing Council (`src/council.py`, fanout/debate/verify) already does
the multi-model council: members never score each other, the chair is a
separate non-voting seat, others' answers are anonymised + shuffled, and
the chair weighs arguments not counts. The Hermes pacer now protects it:
`max_parallel_requests=1` per key means a 4-member debate walks keys
instead of storming one. See `website/providers-auto-council.md`.

## Council: fanout that walks instead of storming (Track E3)

The council (`src/council.py`, `POST /api/council/run`) already made separate
calls per member; the pacer now governs them:

- **Per-key spacing.** Every council call goes through `llm_core`, so it is
  paced by `src/llm_pacing.py` (Track E2) — one key never dispatches two
  members at once, and a 4-member council spread over 4 keys runs in parallel.
- **Member + chair fallbacks.** A member's answer may nominate `fallbacks`
  (refs tried in order when the primary fails, is capped, or declines); the
  chair has `chair_fallbacks`. A 429 or spent `:free` budget on one endpoint
  no longer costs the council a seat — the event reports `answered_ref` so
  the UI can show `fallback: <model>`.
- **"Build my council".** `POST /api/council/build` fills seats from the saved
  Auto pool: distinct models first (one seat per ref), a non-free/cloud chair,
  distinct persona per seat, other pool models become seat fallbacks,
  keep-local is hard, excluded models are never picked, and the response
  includes the call estimate plus a per-endpoint RPM note. The Council tab
  has a **Build my council** button that calls it.

## Where you see it run (Track E4)

Provider hub → **Hermes** tab. It is a thin renderer over `POST /api/hermes/run`:

- task box, model tier (Tier C by default — the fast tool-calling tier), and the
  caps the loop will respect (`max_steps`, `max_tool_calls`),
- a live row per event: `step` (model turn), `tool` (name + ok/failed + output),
  `compact` (transcript compaction), `done` / `error`,
- a running budget line — `4/12 steps · 3/20 tool calls · 1 compaction` — so a
  runaway loop is visible before it hits the cap,
- on open, one line of state from `GET /api/hermes/status`: litellm version (or
  the `llm_core` fallback warning), NVIDIA key count, the `:free` daily cap, and
  whether app-path pacing is off.

Pure helpers (`hermesStepRow`, `hermesRunState`, `hermesBudgetText`,
`hermesStatusText`) are exported and tested under Node, same as the Team tab.

## One set of laws for the whole app (Track E2)

The chat, agent and task paths (`src/llm_core.py`) go through the key pool, not
the Router — so they had cooldowns but no spacing. `src/llm_pacing.py` closes
that: before every dispatch to a host with a **published** limit, the call waits
its turn on the same `KeyPacer` registry the harness uses.

| Host | Spacing | Window | Daily |
|---|---|---|---|
| `openrouter.ai` | 3.40 s | 18 RPM | 50 (or 1,000 with `ODYSSEUS_OPENROUTER_DAILY_CAP=1000`) |
| `integrate.api.nvidia.com` | 1.60 s | 38 RPM | — |
| `api.groq.com` | 2.00 s | 30 RPM | 1,000 |

Everything else — local Ollama/LM Studio, paid OpenAI/Anthropic/xAI, unknown
hosts — is untouched, so the app never gains latency it cannot justify. Pacing
is per key, so a 3-key pool stays 3× faster than a 1-key pool. A spent `:free`
daily budget raises `429` **before** the request is sent, which is the same
answer the provider would have given, minus the wasted call.

Opt-in extra: `ODYSSEUS_OPENROUTER_MODEL_SELECTOR=1` rewrites *background*
workloads on OpenRouter to `<model>:free` so scheduled jobs cannot spend the
operator's credits. Foreground turns are never rewritten. `ODYSSEUS_LLM_PACING=0`
turns the whole thing off.

`GET /api/hermes/status` reports both halves: `pacers` (harness) and
`app_pacing` (chat path), with the paced hosts and the `:free` daily cap.

## Why tools/MCP stopped failing (Track E5)

1. **Pacing before dispatch** — the loop can never put two requests on one
   key at once, and `:free` caps refuse before a 429 burns quota.
2. **Failures are data** — a failing tool/MCP/request returns
   `{"ok": false}` and the loop continues with the error in context.
3. **Timeout, then one retry, then a visible error** — every harness tool runs
   behind `asyncio.wait_for` on its thread hop, so a wedged read or command
   returns `{"ok": false, "timeout": true}` instead of blocking the loop.
   `dispatch_with_retry` retries only *transient* failures once (permission
   denied, resource busy, Windows file locks, timeout) and never a permanent
   one. On the app side, `ODYSSEUS_MCP_CALL_TIMEOUT_S` (default 60 s) bounds
   every non-browser MCP call; a hung server is disconnected so the next call
   reconnects, and the failure is tagged `mcp_timeout`.
4. **Compaction** — old tool results summarise instead of growing the
   transcript until the model chokes.
5. **Caps** — `max_steps` / `max_tool_calls` bound a runaway model.
6. **No-progress detector** — the same tool called with the same canonical
   arguments twice in a row means the loop is spinning. The run stops with
   `stopped: "no_progress"` and the model's last reasoning instead of burning
   the step cap. `HarnessConfig.max_repeats` defaults to 2 (`0` disables);
   tool events carry a `repeat` count so the pane can show it.

## Test

```bash
python verify_harness.py                       # 8/8, no network, no keys
cd hermes-lite-harness && python verify_harness.py   # 8/8, flat twin
python -m pytest tests/test_hermes_pacer.py tests/test_hermes_models.py \
  tests/test_hermes_tools.py tests/test_hermes_harness.py \
  tests/test_agent_team.py tests/test_hermes_router.py \
  tests/test_hermes_router_e2e.py tests/test_hermes_routes.py \
  tests/test_hermes_standalone_twin.py tests/test_llm_pacing.py \
  tests/test_llm_core_pacing_wiring.py tests/test_mcp_call_timeout.py -q
```
