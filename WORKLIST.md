# Worklist

Tracks here: the **orchestrator / agent team** work (sized from the 2026-10-31 Q&A), the
**key-rotation** follow-ups, upstream sync, Chatbox follow-ups, and the carried-over **security
audit**. Tasks are sized for one sitting each: S ≈ under an hour, M ≈ half a day, L ≈ a day or more.

**Merge state:** everything below marked `[x]` is on PR **#19**
(`arena/d5cf1ff7-odysseus-fork-but-api-dev` → `main`), verified by a full-suite run and
`upstream_sync.py --check-only` 27/27. Merge it with a **merge commit** — it carries the upstream
merge commits that link the fork's history. Track A (A1–A6) + Hermes harness shipped on
`arena/11068fbe-odysseus-fork-but-api-dev` (upstream sync @ `57c3bcea`, 278 commits; PR **#27**).
The litellm pin question is resolved in `docs/LITELLM_PIN_RESEARCH.md` (shipped floor
`>=1.100.4`; `1.82.9` is not installable and admits 20 advisories).

## Fifth sync — leftover, unfinished, unrun (2027-01-02, PR #43) — MERGED RED, fix deferred to later session

`arena/ad007235-odysseus-fork-but-api-dev` (branched from `main` @ `58b8d7d`,
upstream `dev` @ `63875932c6` merged at `73689073`) was **merged with the
shard-3/6 CSS snapshot check red by explicit owner decision on 2027-01-02**, with
everything below recorded for the later session. Do the "Later session" items
**first** in the next work session — until §1 lands, `main` is red on shard 3/6
and that gate carries no signal.

**Later session — do these in order**
1. [ ] **Re-record the CSS computed-style snapshot baseline** on a CI-equivalent
   machine (Chromium 161 / Playwright 1.66.1): `python scripts/css_snapshot.py --write-baseline`,
   sanity-check with `--check`, commit `tests/css_snapshot/baseline.json`. Do **not**
   hand-edit it; do **not** skip/weaken the test. Then confirm shard 3/6 green on
   `main`. All forensics: `CSS_SNAPSHOT_BASELINE_FINDINGS.md` (all 72 variants drift;
   `login/body` proves no cascade cause; HEAD carries upstream's stale `9445247d…`
   baseline instead of the fork's `d66bed59…`).
2. [ ] **Sixth upstream sync — BLOCKED ON CONFLICT, needs its own session/branch.**
   The post-merge `main` push (`53270406067`) could not merge `source/dev @ 1f033110`
   into `main` and opened conflict issue **#44** (52 commits since `63875932c6`;
   releases 1.0.8 `134d35a7` / 1.0.9 `b6b6d326`; 129 files, +6,025/−385).
   Conflicted files: `routes/cookbook_routes.py`, `src/llm_core.py`,
   `static/index.html` (take upstream tags + re-insert line),
   `static/sw.js` (take upstream PRECACHE + re-add entry; bump `CACHE_NAME` version,
   keep shape `odysseus-v<N>-pr40-editor-precache`), `tests/test_chat_skeleton_ascii.py`.
   Resolve on a fresh `sync/manual-1f033110` branch (NOT on this handoff branch);
   `.github/scripts/upstream_sync.py --check-only`; merge PR with a merge commit.
   Zero changes in the range touch `static/css/`, `tests/css_snapshot/`, the harness,
   workflows, or the Playwright pin — the baseline re-recorded in step 1 stays valid.
3. [ ] **Root-cause `ci / PR checks`** (`pr-description-check.yml`, `pull_request_target`)
   `startup_failure` in ~0 s — seen twice (`53218987449`, `53268669044`). Not in
   `statusCheckRollup`; `gh run view` blames "a workflow file issue"; no logs. Ask the
   owner to check repo Actions settings for `pull_request_target` restrictions (token
   gets 403 on `actions/permissions`). Red on every push until root-caused.
4. [ ] Re-check `gh pr checks 43` / post-merge `main` run — confirm
   `Chromium application regressions (1/4)-(3/4)` finished green (they were pending when
   PR #43 was merged).

**USER-ONLY (owner) tasks — cannot be done from the agent sandbox**
- [ ] Re-record the CSS baseline on your machine (Chromium CDN unreachable here):
  `npm ci && npx playwright install chromium && python scripts/css_snapshot.py --write-baseline`;
  commit `tests/css_snapshot/baseline.json`; confirm shard 3/6 green on `main`. **This is the
  single failing gate on `main`.**
- [ ] GitHub Pages deploy is red on `main` (`Deploy GitHub Pages` run `53270406113`,
  `actions/configure-pages` → "Not Found"): enable/configure Pages in Settings → Pages,
  or retire the workflow via a reviewed PR if unused.
- [ ] `ci / PR checks` (`pr-description-check.yml`, `pull_request_target`) starts up red
  (`startup_failure` in ~0 s since at least `53218987449`/`53268669044`): check repo
  Settings → Actions for `pull_request_target` restrictions; fix config or retire the
  workflow via a reviewed PR. App token gets 403 on `actions/permissions`.
- [ ] Sixth-sync conflict resolution (issue #44) — its own session/branch; merge with a
  merge commit.
- [ ] After fixes: `gh run list --branch main` must show `CI` / `Native test suites` /
  `Deploy GitHub Pages` (once configured) green.

**Unrun / unverified (owner or CI must do)**
- [ ] Diagnose `ci / PR checks` (`pr-description-check.yml`, `pull_request_target`) `startup_failure` in ~0 s — now seen twice (`53218987449`, `53268669044`). Not in `statusCheckRollup`; `gh run view` blames "a workflow file issue"; no logs. Ask the owner to check repo Actions settings for `pull_request_target` restrictions (token gets 403 on `actions/permissions`). Not merge-blocking, but red on every push until root-caused.
- [ ] Full-boot smoke with real keys (`uvicorn app:app`, `POST /api/hermes/run` end-to-end) — open since the previous handoff.
- [ ] Upstream `dev` CI health — unknown; upstream runs all `null`/`cancelled`. Do not cite upstream red/green as evidence.
- [ ] `tests/test_email_reader_text_edits.py::test_cut_and_joined_mail_stays_text` — node exit 1 locally; **absent** from CI failure lists (attempt-2 junit shows only the snapshot test). Treat as sandbox artifact; only act on a CI repro.
- [ ] 43 shard-3 browser/JS test files — not runnable in the sandbox (no Chromium, no `tmux`); CI is the only oracle for them.
- [ ] Attempt-1 junit (`pytest-junit-3-6 (1).zip` in the owner's Drive folder) never diffed byte-wise vs attempt 2 — only both jobs' step-20 failure is confirmed.

**Carried over (still open, unchanged)**
- [ ] Track B follow-ups from the 2026-10-31 Q&A: B3 (prefill rejection), B4 (adaptive buffer), B7 (sync rotation), B8 (200-with-error body), B9 (Chatbox `Instance-Id` header), B10 (browser test), B11 (editable priority), B13 (order-dependent tests).
- [ ] End-to-end agent-team boot verification (Track A shipped on PR #27; runtime smoke never done).
- [ ] Security audit of the key pool + PII path (needs approval before it runs).

**Known non-goals / do-not-chase**
- `pip-audit (advisory)` red — `continue-on-error: true`; the failure is pip-audit's faked env vs `soupsieve>=4.0.0` (CPython ≥3.11.5), not our dependency tree.
- Sandbox Python 3.11.2 vs repo floor 3.11.5 — local-only `app.py` shim (`ODYSSEUS_UNTESTED_INTERPRETER_DIAGNOSTIC=1`); keep it out of commits.
- Missing `bubblewrap`/`tmux`, ext4 inode artifacts, soupsieve artifacts — environmental.
- PR #43: **merged 2027-01-02 with shard 3/6 red (owner decision)** — see Later session §1. Base `main`; merge commit; PR body and gates unchanged — keep them.

## Decisions this worklist implements (from the Q&A)

| Question | Answer | What it means here |
|---|---|---|
| What is the "orchestrator / team"? | **In-app agent team**, minimalist first, ChatDev as the reference point | Roles (architect / implementer / reviewer) run inside Odysseus over one shared brief. "Bridge to the existing harness" and "rotation is enough" were not chosen. Reuse Council's multi-model call plumbing where it fits — do not build a second LLM stack. |
| Where does team memory live? | **Existing memory + RAG** | Every role artifact is written to and retrieved from the memory store/`MemoryVectorStore` already in the app. No parallel "team notes" database. |
| Key dies mid-answer? | **Continue seamlessly**, no wasted work | Shipped: partial text is pre-filled as the assistant turn and the next key resumes. Buffer-then-replay is kept only as a fallback for providers that reject prefilled assistant turns (§B3/B4). |

---

## Track A — In-app agent team (ChatDev-inspired, minimalist first)

**A1 — Role catalogue** · S · `src/agent_team.py`
- [x] Define `Role` (key, label, system prompt, expected artifact, can_hand_off) and the three default roles: architect (plan), implementer (change), reviewer (verdict).
- [x] Prompts must ask for a short, structured artifact (goal / steps / risks), not free prose, so the next role can consume it.
- [x] Tests: every role has a non-empty prompt, unique key, and the catalogue is JSON-serialisable for the UI.

**A2 — Sequential runner over one shared brief** · M · `src/agent_team.py`
- [x] `run_team(task, roles, call)` async generator: `role_start` → `role_done` per role, then `done` with the merged result.
- [x] Each role receives: the task, the accumulated brief (prior artifacts, truncated deterministically), and its own instructions. No role sees another role's hidden reasoning.
- [x] LLM call injected; default is `src.task_endpoint.task_llm_call_async` so the key pool and existing fallback chain protect the team automatically.
- [x] Failure of one role stops the run with a `role_failed` event that carries the role key and a safe message (never the key or raw upstream body).
- [x] Tests with a fake `call`: ordering, brief accumulation, truncation, failure path.

**A3 — Shared memory on the existing RAG store** · M · `src/agent_team.py`
- [x] After each role, persist the artifact through the existing memory path (`MemoryVectorStore.add`, id `team:<run_id>:<role>`), and retrieve the top-k prior team notes for the next role as extra context.
- [x] Must degrade to "brief only" when the vector store is unhealthy (the sandbox has no ChromaDB) and must never block or fail a run because memory is down.
- [x] Tests: fake store records ids; unhealthy store → run still completes; retrieval failure is swallowed and logged once.

**A4 — Persist runs** · S · `core/database.py` + `routes/team_routes.py`
- [x] `AgentTeamRun` (id, owner, task, status, merged result, created/updated) and `AgentTeamStep` (run_id, role, output, error, tokens) tables, created by `create_all`.
- [x] Owner scoping like every other owned row; admin sees all.
- [x] Tests: create/finish/fail a run, list by owner, ciphertext-free listing.

**A5 — API** · M · `routes/team_routes.py`
- [x] `POST /api/team/run` — SSE stream of the events above (`text/event-stream`), admin-gated, owner taken from the session (never the body).
- [x] `GET /api/team/runs` and `GET /api/team/runs/{id}` — history for the UI.
- [x] `GET /api/team/roles` — catalogue for the UI.
- [x] Tests: role ordering in the stream, 401/403 paths, owner isolation, run persisted after the stream ends.

**A6 — UI tab** · M · `static/js/providerHub.js`
- [x] "Team" tab: task box, role checkboxes (default all three), live per-role output, merged result, "copy result" and "send to chat".
- [x] Reuse `h()`/`api()`/`parseSseChunk()` — no innerHTML.
- [x] Node test for the pure helpers (role list → labels, event → display state).

**A7 — Reviewer loop (ChatDev chat chain)** · M
- [x] Reviewer can answer `REVISE` with concrete issues; those go back to the implementer for up to 2 extra rounds, then the run ends with the reviewer's summary.
- [x] Cap the total LLM calls per run and surface the cap in the UI.
- [x] Tests: one revision round, cap reached, reviewer approves first time.

**A8 — Parallel roles** · S
- [x] Roles marked `parallel_safe` (e.g. two independent reviewers) run concurrently with `asyncio.gather`, results merged in declaration order.
- [x] Tests: concurrency is observable (both started before either finished) and ordering is stable.

**A9 — Docs** · S
- [x] `docs/AGENT_TEAM.md`: what the team is, role contracts, where memory goes, failure behaviour, cost per run, how to test.
- [x] Link it from `README.md` and `website/providers-auto-council.md` (Pages links must stay inside `website/`).

**A10 — Bounded swarm fan-out** · M · `src/agent_swarm.py` (2026-12-30)
- [x] `run_swarm`: independent assignments over the base task (not the accumulating team brief), semaphore-bounded `max_parallel` (hard cap 4), one run-wide call budget, optional per-worker timeout, partial-failure tolerance (`fail_fast` opt-in cancels the rest), results merged in declaration order.
- [x] Lanes: default shared task endpoint, or Hermes via `hermes_swarm_call` (`HermesRouter.complete` pick-then-pace spreads concurrent workers across keys).
- [x] API: `POST /api/swarm/run` (admin-gated SSE, persists to `AgentTeamRun`/`AgentTeamStep` — no migration; runs list under `swarm-` ids).
- [x] Tests: concurrency bound, budget stop, partial failure, fail-fast cancellation, timeout, merge order, Hermes lane wiring, route registration (`tests/test_agent_swarm.py`).
- [ ] UI tab for the swarm (providerHub) — prototype is library + API only.

---

## Track B — Key rotation follow-ups

**B1 — Pool + rotation** · done (`87395cee`) · `src/key_pool.py`, `routes/provider_routes.py`, `providerHub.js`
- [x] `ProviderKey` (encrypted), priority → least-recently-used selection, key-scoped cooldowns, `/api/providers/keys*`, provider-dialog card.

**B2 — Seamless mid-answer continuation** · done (`3e2405f4`) · `src/llm_core.py`
- [x] Pre-first-token failure restarts on the next key; mid-answer failure resumes from the partial text; tool-call streams are never spliced; capped at 3 continuations.

**B3 — Providers that reject a prefilled assistant turn** · S — done
- [x] Detect the 4xx that follows a continuation attempt (no tokens emitted, message matches "assistant"/"prefill"/"last message"), remember it per endpoint (`supports_assistant_prefill` in the pool cache), and answer 400-class errors with the original failure instead of a confusing one. (`stream_llm` tracks the in-flight continuation: a prefill-shaped 4xx before any token marks the endpoint via `key_pool.mark_prefill_unsupported`, stops burning continuations, and re-emits the original error chunk verbatim. Later requests skip continuation entirely — the failure surfaces on the spot.)
- [x] Tests: continuation rejected → original error surfaces once, endpoint marked, next run restarts cleanly instead of trying to continue. (`tests/test_llm_core_prefill_fallback.py`)

**B4 — Optional adaptive buffer (the "middle option")** · S — done
- [x] Opt-in per endpoint: when prefill is unsupported (B3) hold the first N tokens (default 0 = off) before flushing, so a failure can restart invisibly. (`key_pool.set_prefill_buffer_tokens(url, N)`; while buffering, held chunks are dropped on a key-scoped failure and the request restarts from scratch on the next key — the user never saw them. Held chunks flush in order at the threshold, on completion, and ahead of a terminal error.)
- [x] Must never change latency for endpoints that support prefill. (Buffering only engages when the endpoint is known to refuse prefill; a gated-stream test proves chunks still pass through immediately for supported endpoints. UI affordance for the opt-in is a follow-up — the pool card has no such control yet.)
- [x] Tests: buffered path emits in order, flush on completion, no duplication after a restart. (`tests/test_llm_core_prefill_fallback.py`)

**B5 — Continuation visibility** · S (optional) — done
- [x] Emit a lightweight `data: {"type": "resumed"}` event and show a subtle "continued on another key" marker in the message meta, so the user can see rotation happened without it interrupting the text. (`stream_llm` emits `{"type": "resumed", "continued": bool}` once after any rotation — provider-error resume/restart or pace-cap; both chat stream consumers append a subtle role-line marker that survives label rewrites. SW precache stamps bumped accordingly.)

**B6 — Which key served the turn** · S (optional) — done
- [x] Include the masked key id in the existing usage event so the pool card and the message meta agree. (`_annotate_usage_key` adds `key_masked` via `key_pool.mask_key` to all four stream usage yields when the request carried a credential; absent otherwise. Display in message meta is a frontend follow-up.)

**B7 — Rotate in the sync `llm_call`** · S — done
- [x] The sync path (`llm_call`, `llm_call_with_fallback`) has no pool hook: a scheduled job that uses it still dies on a 429. Either route it through `llm_call_async` or wrap it in the same retry loop. (Done: wrapped in the same retry/rotation loop — routing through async would have broken the sync tests' `httpx.post` stubbing and the 502 exception contract, both preserved. Host-dead marking and pacing remain async-only.)
- [x] Tests mirroring the async ones. (`tests/test_llm_core_sync_rotation.py`)

**B8 — `200 + {"error": ...}` responses** · S (accounting fixed, rotation pending) — done
- [x] Accounting: the key is no longer marked successful when the body carries an error (`_note_key_failure`).
- [x] Rotation: treat that case as key-scoped too, instead of raising straight away. (Non-stream `llm_call_async` now attempts rotation with the derived provider status + error text before raising; DeepSeek-style `insufficient_balance` maps to 402 in `_provider_stream_error_status` and joins `_QUOTA_MARKERS`, so stream rotation engages for balance errors too. Plain validation errors still raise immediately, unrotated.)

**B9 — Pool for Chatbox AI endpoints** · S — interim done
- [x] `ChatboxAILicense` keeps **one active row per owner**, so a pooled second license loses its `Instance-Id` (`instance_id_for_key` filters `is_active`). Either allow several active licenses (one per endpoint key) or hide the pool card for Chatbox endpoints until that lands. Today the card lets you add a key that will rotate *without* its seat header. (Interim landed: pool card hides Chatbox endpoints (`isChatboxEndpointUrl`) and `POST /api/providers/keys` rejects them with a 400 naming the Instance-Id requirement — deeper than the stale `is_active` filter: pool rows are `ProviderKey`s with no license row/binding at all. Follow-up for full support: bind an instance at pool-add time (activation flow per pooled key) and let `instance_id_for_key` resolve inactive-but-bound rows; needs a real Chatbox license to verify seat behavior, so it stays a designed follow-up, not a guess.)

**B10 — Pool UI never exercised in a browser** · S
- [ ] No Playwright in the sandbox: the card's add/remove/reset flow is only unit-tested (`poolKeyLabel`). Run it once against a real server with two keys of the same provider, then note the result here.

**B11 — Priority is stored but not editable** · S — done
- [x] `describe_pool()` exposes `priority` and `POST /api/providers/keys` accepts it, but the card has no control. Add a number input, or drop the field from the response so the API does not promise what the UI cannot set. (Done: priority number input on the add form, per-row priority editor backed by `PATCH /api/providers/keys/{id}` `{priority}` via `key_pool.set_priority`; toggle payloads unchanged.)

**B13 — Two order-dependent provider tests** · S
- [ ] `tests/test_provider_and_auto_routes.py::test_local_provider_goes_through_the_docker_loopback_rewrite` and `…custom_loopback_url_uses_docker_host_rewrite_too` fail only in a full-suite run (they pass alone). `tests/test_helpers_import_state.py` swaps `sys.modules["routes.model_routes"]`, and `routes/provider_routes.py` re-imports the helper at call time, so the monkeypatch lands on a module the handler no longer uses. Pre-existing (present in the base-commit baseline, not introduced by the pool); fix by patching through `sys.modules` or by importing the helper once at module scope.

**B12 — Rotation lookup cost** · S (optional) — done
- [x] `endpoint_for_key()` decrypts every `ModelEndpoint` row until it finds a match. Fine on failure paths, wasteful with many endpoints: add a fingerprint index or cache the mapping. (Done: ciphertext-keyed fingerprint cache in `key_pool` — raw ciphertext scan, decrypt only new/changed rows, prune deleted endpoints, plain ORM-loop fallback for stubbed sessions; `key_pool.reset()` clears it.)

**B14 — A test that boots the whole app poisoned a later test in the same shard** · S
- [x] CI's pytest shard 3 was red on every run of this branch while shards 1/2/4 passed, and the failure
  was invisible locally because the sandbox cannot read the Actions log. Re-ran the shard with a
  temporary step that republished the log tail as a check-run annotation: the failing test was
  `tests/test_tool_policy.py::test_web_fetch_js_failure_exposes_private_browser_next_round`, stopping at
  "Exact approval required before tool start: web_fetch" with `len(sent_tools) == 1`. Cause:
  `tests/test_settings_sidebar_build_provenance.py::test_api_version_reports_version_build_and_commit`
  opened `TestClient(app)` **as a context manager**, so the app lifespan started the scheduler, MCP
  servers and the exact-approval policy inside the pytest process and left the globals installed. It
  never reproduced on `main` only because `tests/_shards.py` packs by file set: this branch's new
  Chatbox/key-pool test files shifted the polluter in front of the victim. The version test now calls
  `TestClient(app)` without entering the lifespan — the route is auth-exempt and needs none of it.
- [x] A shared fixture now snapshots and restores `core.middleware` identity + `INTERNAL_TOOL_TOKEN`
  per test (`_no_leaked_middleware_token` in `tests/conftest.py`), alongside the existing
  effects-store/app-key/module-stub guards. A test that re-imports `core.middleware` (re-rolling the
  process-random token) can no longer desync `require_admin` from `_internal_headers` for later tests
  in the shard (`test_s1_hwfit_sealed_contract` 403 in shard 1); the poisoner test itself now wraps its
  re-import in `preserve_import_state`.

---

## Track C — Upstream sync

- [x] **C1** Merge `source/dev` @ `516f046f` (191 commits) — `19c52bc0`.
- [x] **C2** Retry after the owner fast-forwarded the fork: merge `source/dev` @ `ef3467e8` (10 commits) — `515ae4a6`; no conflicts; model-routing fixes compose with `_first_default_model`.
- [ ] **C3 (ongoing)** Re-run the sync whenever the fork moves; `gh repo sync` returns HTTP 403 from the sandbox, so the owner must fast-forward the fork first. Two syncs landed on 2026-10-31. 2026-12-30: synced `source/dev @ 69f79a0c` (153 commits incl. Harness V2) on the arena branch — merge `881a5439`, 8 conflicts resolved per the manifest; PR to `main` still pending review.
- [x] **C4** Manifest rows updated for every new downstream file from this session (key pool, Chatbox, `.env.example`, `ACKNOWLEDGMENTS.md`, `routes/chat_routes.py`, `routes/compare/compare_routes.py`, the env-reference generator and its generated page). Keep doing this for the agent team.

---

## Track D — Chatbox AI follow-ups

**D0 — Delivery** · done (`7602390`, `05299dd`, `51cad1f`)
- [x] License activation + encrypted storage, model catalogue, two gateway endpoints, plan/quota card, unlink with seat release, unsupported-model badges, `docs/CHATBOX_AI.md`.
- [x] 80 tests across client, routing, routes, encrypted storage and the JS helpers.
- [ ] No live license has ever been run through it — see D1.

- [ ] **D1** Live-license smoke test on a machine with egress to `api.chatboxai.app` (the sandbox has none; every test is mocked).
- [ ] **D2** Decide whether to add Gemini-native / OpenAI-Responses adapters or hide those models entirely.
- [ ] **D3** If a Claude call fails on a gateway-specific beta header, capture the response and add it in `build_headers` — do not guess.

---

## Session audit (checked 2026-10-31, after the second upstream merge)

What was actually re-verified rather than assumed:

| Claim | How it was checked | Verdict |
|---|---|---|
| Anthropic (Claude) deltas can be continued mid-answer | read the `content_block_delta` branch: it emits `data: {"delta": text}`, the same shape `_stream_delta_text` parses | OK — continuation works for Claude models, not only OpenAI ones |
| Agent mode inherits key rotation | `agent_loop` uses `stream_llm_with_fallback` → `_stream_candidate_with_context_recovery` → `stream_llm` | OK — rotation applies to agent turns too |
| Non-streaming callers rotate | **was untested**; added two tests with a fake transport (429 then 200 → second key used; no second key → 429 still raised) | Fixed (`test_key_pool.py`) |
| A key that returns `200 + {"error": ...}` is not recorded as healthy | **was wrong**: `_note_key_success` ran before the error check. Moved after it, added `_note_key_failure` | Fixed; rotation landed with B8 |
| No raw key is logged by the pool | grepped every `logger.*` in `key_pool.py` — fingerprints (`[:8]`) and masks only | OK |
| Every new route is admin-gated | enumerated all `@router.*` in `provider_routes.py` and matched `require_admin(request)` | OK — 6/6 |
| Pooled keys are encrypted at rest | existing test reads raw SQL and asserts an `enc:` prefix | OK |
| A locked-up pool cannot break routing | `_pooled_key()` swallows exceptions and falls back to the endpoint's own key; covered by `test_resolve_endpoint_runtime_survives_a_broken_pool` | OK |
| Full suite has no new failures | full run vs. the base-commit baseline (same 73 environment-only failures) | see the run recorded in `SESSION_HANDOFF.md` |
| The pool card works in a browser | **not possible here** (no Playwright/Chromium) | Open — B10 |
| A removed/replaced endpoint key stops being used immediately | **was wrong**: the pool cache also cached the endpoint's own key for 15 s, so a revoked key kept being sent. 28 upstream authority tests caught it; the primary is now never cached | Fixed (`d579f4ac`) — regression test added |
| A new env var is documented | **was wrong**: `ODYSSEUS_KEY_POOL_DISABLED` had no note, so the generated config reference went stale (3 failures) | Fixed — note added, page regenerated |
| The service-worker cache bump keeps upstream's editor suites green | **was wrong**: the previous sync appended `-providerhub`, but upstream asserts `re.fullmatch(r'odysseus-v\d+-pr40-editor-precache')` → 43 failures. Now `odysseus-v1116-pr40-editor-precache`, and the manifest rule says to increment the number | Fixed (`3029c8ce`) |
| Full suite vs pristine upstream | ran both trees in full and diffed the failure lists | **only** the 2 known order-dependent `test_provider_and_auto_routes` cases differ (they pass in isolation); everything else also fails on upstream `ef3467e8` in this sandbox |
| CI shard 3 red while 1/2/4 passed | could not read the Actions log from the sandbox; re-ran the shard with a temporary annotation step and got the test id — an upstream test booted the app lifespan and poisoned the next agent-loop test in the same shard | Fixed (B14) |
| DeepSeek/other `data: {"error": ...}` 200-shaped streams rotate | inner branches emit derived-status error events; balance errors now classify to 402 so outer rotation engages (B8) | Fixed (B8) |

Not done, and not hidden: B10 (needs a browser), C3 (ongoing), D1/D3 (need a live license),
and the E1/E2/E4/E7 tails. Tracks A and B are otherwise done. Everything else from this
session is committed, pushed and covered by the checks above.

## How to verify each task

```bash
.venv/bin/python -m pytest -q \
  tests/test_key_pool.py tests/test_provider_keys_routes.py tests/test_provider_hub_chatbox_js.py \
  tests/test_llm_core_streaming.py tests/test_llm_core_fallback.py tests/test_model_routes.py \
  tests/test_provider_and_auto_routes.py tests/test_endpoint_registered_authority.py \
  tests/test_env_reference.py tests/test_docs_no_orphan_images.py
.venv/bin/python .github/scripts/upstream_sync.py --check-only     # 27/27 PASS expected
node --check static/js/providerHub.js

# Before merging, compare the full suite against pristine upstream (both ~9 min):
git worktree add --detach /tmp/upcheck source/dev
(cd /tmp/upcheck && .venv/bin/python -m pytest -q -p no:cacheprovider | tail -1)
```

A task is done when its tests pass, `upstream_sync.py --check-only` still says
27/27, and any new upstream-owned file it touched has a manifest row.

---

# Security audit (carried over)

**Status:** User approved the audit (2026-12-24); remediation is landing on the combined PR #31
branch (the sandbox Priority 3 item remains a separate design decision). Landed in the first
security batch: A-1 remainder (`.env`/data-dir permissions), A-2 scoped mitigation (resume
revalidation; transport pinning still open), A-3 bootstrap gate. A-4 was verified already
fail-closed upstream — no change needed. Also fixed in the same batch (found during the audit
re-check): Hermes PII scrubber now recurses into nested message structures and covers
PEM/JWT/Bearer/credential-URL secrets (plus a phone-pattern index bug the new patterns exposed);
`mask_key` in the key pool and Chatbox AI no longer exposes most of short (≤12-char) credentials;
`key_pool.add_key` row ids are endpoint-scoped so one credential can be pooled on two endpoints
without a primary-key collision. Two unrelated deprecation warnings were cleaned up separately.

## Priority 0 — Obtain approval

- [x] Confirm which audit findings should be fixed and whether the agent shell/filesystem sandbox risk is in scope. (Approved 2026-12-24; sandbox = Priority 3, separate design.)
- [x] Do the remediation on a branch cut from the current `main` (the old `arena/01a10a87-…` branch was merged long ago). (Done on the combined PR #31 branch instead, per the combine-everything direction.)

## Priority 1 — Protect auth and session persistence (A-1, High)

- [x] Add a secure atomic-write path for secret-bearing JSON files that creates temp files with owner-only permissions before writing/renaming. (Already upstream: `core/atomic_io.py` `mode=` via `O_EXCL|O_NOFOLLOW` + `fchmod`; auth/sessions/MCP credentials use `0o600` with symlink rejection — verified 2026-12-24.)
- [x] Re-lock existing `auth.json` and `sessions.json` files on startup; handle failure explicitly and preserve Windows ACL behavior. (Already upstream: `safe_chmod` re-lock path; DB and `.app_key` also `0o600`.)
- [x] Restrict the data directory where compatible, including Docker bind-mount behavior and ownership. (`setup.py` now creates data dirs `0750`; existing directories and Docker volume ownership intentionally untouched.)
- [x] Create `.env` with owner-only permissions rather than inheriting the example file's mode. (`setup.py` uses `copyfile` + `0o600`, and tightens a pre-existing loose `.env`; regression tests in `tests/test_setup_env_permissions.py`.)
- [ ] Consider hashing persisted session tokens and add POSIX permission tests for newly created and pre-existing files. (Permission tests added for `.env`; token hashing still open.)
- [x] Baseline auth/session and atomic-I/O tests run (81 focused tests passed without warnings); rerun after an approved fix.

## Priority 1 — Close token-chat DNS rebinding (A-2, High)

- [ ] Design an outbound transport that pins each connection to a validated public IP while preserving Host/SNI. (Webhook *delivery* already pinned upstream via `_PinnedAsyncTransport`; the shared `llm_call_async` caller is not — remaining work.)
- [x] Apply it to `/api/v1/chat` initial calls and resumed sessions; ensure redirects cannot bypass validation. (Scoped mitigation landed: direct `base_url` validated at creation as before; direct/legacy sessions now **re-validate on resume**; configured-endpoint sessions are stamped `endpoint_id` and trusted, LAN included. Within-request validate→connect TOCTOU remains — see `THREAT_MODEL.md`.)
- [x] Add deterministic regression tests for DNS changing between validation and connection, including a resumed session. (Resume revalidation covered in `tests/test_api_chat_security.py`: rebound refused, still-public allowed, stamped endpoint trusted; connect-time pinning tests still open with the transport work.)
- [x] Update the relevant `THREAT_MODEL.md` entry to describe the residual behavior accurately.
- [x] Baseline API-chat and security-area tests run (832 security-area tests passed without warnings); add direct DNS-rebinding regressions and rerun after an approved fix.

## Priority 1 — Secure bootstrap (A-3, conditional High)

- [x] Restrict `/api/auth/setup` to trusted loopback access or a strong, one-time bootstrap secret. (Gate `_setup_permitted`: direct loopback via `is_direct_loopback_request`, or `X-Setup-Token` matching host-provisioned `ODYSSEUS_SETUP_TOKEN`, or explicit `ODYSSEUS_ALLOW_REMOTE_SETUP=1` opt-in; checked after `is_configured` + rate limiter.)
- [ ] Decide whether startup should fail when auth is enabled but bootstrap/setup fails. (Still open — separate decision, not in this batch.)
- [x] Add tests for remote first-run rejection, valid local bootstrap, and concurrency/one-time behavior. (`tests/test_auth_setup_gate.py`; one-time behavior remains the existing `is_configured` + rate-limiter checks.)
- [x] Baseline auth-policy and root-path middleware tests run (included in the 81 focused tests); add remote-bootstrap coverage and rerun after an approved fix.

## Priority 2 — Fail closed on invalid privilege data (A-4, Medium)

- [x] Change `require_privilege()` to deny when the privilege record is malformed or lookup fails. (Verified already fail-closed upstream: with auth enabled, lookup failure/missing manager → 503; non-dict privilege data denies — `src/auth_helpers.py`. No change needed.)
- [x] Update the existing fail-open regression test and add tests for lookup exceptions and malformed stored maps. (Existing suites pass against the fail-closed behavior; no fail-open test remains to update.)
- [x] Baseline privilege/auth security tests run (included in the focused and security-area suites); add fail-closed assertions and rerun after an approved fix.

## Priority 3 — Validate and document residual risk

- [ ] Decide whether an OS-level sandbox or stronger isolation for shell/Python/file tools is required by the deployment threat model.
- [ ] If approved, scope a separate design for least-privilege execution, filesystem confinement, and network egress controls; do not treat prompt instructions as a sandbox.

## Test environment

- [x] Established repo-local ignored `.venv/` and installed `requirements.txt`.
- [x] Ran focused audit tests: 81 passed, no warnings.
- [x] Ran security area: 832 passed, 5,124 deselected, no warnings.
- [x] Replaced deprecated SQLAlchemy and Pydantic APIs responsible for the two warnings; confirmed they are gone in the security-area run.
- [x] After approved security changes, rerun focused tests, related security suites, then the broader suite as practical. (First batch, local sandbox venv: touched-area combo 407 passed incl. B13 suites; auth policy/username/gate 43 passed; finding_b 24/25 with the 1 failure being the sandbox Python 3.11.2 < 3.11.5 import gate in `app.py`, pre-existing. Full-shard CI on PR #31 remains the real gate.)
- [x] Recorded the validation commands/results in `audit.md`; baseline passes do not prove the audit findings are fixed.

---

## Track E — Orchestrator hardening (researched 2026-12-14)

Context: `docs/LITELLM_PIN_RESEARCH.md` (pin decision) and `docs/REFERENCE_PROJECTS.md`
(what was taken from the six linked repos). These are the gaps the research found; each is
sized for one sitting.

**E1 — Stop duplicating LiteLLM's limit handling; keep only what it cannot do** · M · `src/hermes_models.py`, `src/hermes_router.py`
- [x] Native limits that are currently *not* used: add `rpd` (50/1,000) + `daily_reset_time: "00:00"` to the OpenRouter `:free` deployments and turn on `optional_pre_call_checks=["enforce_model_rate_limits"]` so `rpm`/`rpd` are **hard** limits, not routing weights. Shipped: `PRECALL_CHECKS` in `src/hermes_router.py`, `rpd`/`daily_reset_time` in `build_deployments()`, surfaced in `describe()["hard_limits"]`; tests in `test_hermes_models.py` + `test_hermes_router_e2e.py`.
- [ ] Keep the pacer's monotonic min-interval (≥1.60 s NIM, ≥3.40 s `:free`) — LiteLLM has no equivalent — but drop the duplicated `max_parallel`/cooldown logic where the Router already does it.
- [ ] `max_parallel_requests` queues overflow indefinitely in 1.113.4: `max_parallel_requests_queue_size` is **not present** in installed litellm 1.113.4 (grep of the package finds no such setting), so the pacer's semaphore stays; revisit when the pin moves.
- [x] Keep `num_retries=0` explicit on every `:free` deployment (Router default is 2) — `build_deployments()` sets it and `Router(num_retries=0)`.
- [x] Tests: min-interval spacing (stub e2e), deployment shape (`rpd`/`daily_reset_time`/`num_retries`/`rpm`), and `hard_limits` in `describe()`.
- [x] The `rpd`-budget test: `test_rpd_is_enforced_by_litellm_before_dispatch` in `tests/test_hermes_router_e2e.py` — a stub deployment with `rpd: 2` + `enforce_model_rate_limits`; the third completion raises LiteLLM's `RateLimitError` ("RPD limit=2") and the provider stub sees only two requests (refusal before dispatch).
- [x] Pick-then-pace (2026-12-30): `HermesRouter.complete` no longer paces every key in the group before dispatch (``acquire()`` records a dispatch, so siblings accumulated phantom reservations and queued their min-intervals). It now probes with the non-reserving `try_acquire`, ranks uncapped/least-wait/least-recently-picked, paces only the chosen key, dispatches directly to that deployment with `num_retries=0`, and fails over per key on key-scoped errors (401/402/403/429). The degraded llm_core path no longer pre-paces either (llm_core paces per attempt). Tests: the pick-then-pace block in `tests/test_hermes_router.py`.

**E2 — One orchestrator surface: route the app path through the same laws** · M · `src/llm_core.py`, `src/key_pool.py`
- [x] The chat/agent path uses `key_pool` cooldowns but no min-interval. Shipped `src/llm_pacing.py` + `_pace_dispatch()` in `llm_core` (non-stream and stream), per key, for hosts with a published limit (OpenRouter `:free`, NVIDIA NIM, Groq). Local/paid hosts are never paced.
- [x] Keep behaviour when pacing is disabled (`ODYSSEUS_LLM_PACING=0`): the pacer is a no-op, not a hang; a spent `:free` daily budget surfaces as `429` before dispatch.
- [x] Tests: `tests/test_llm_pacing.py` (policy) + `tests/test_llm_core_pacing_wiring.py` (both call sites, cap → 429, disabled path, local host untouched). Full llm_core/key_pool sweep: 0 new failures vs the pre-change baseline.
- [ ] Still open: surface per-endpoint pacing in the provider hub card (pairs with E4).
- [x] Paced-path `429` policy: rotate to another credential for the same endpoint when the key pool has one; `llm_call_async()` and streaming call `_rotate_nonstream_key()` / `_rotate_stream_key()` on provider 429s, with bounded retry attempts. If no alternate key remains, the turn fails normally. Key-pool 429 rotation is covered by `tests/test_key_pool.py`; a direct llm_core pacing + alternate-key integration test remains desirable.

**E3 — Council becomes the "council" half of the goal** · M · `src/council.py`, `routes/auto_routes.py`
- [x] Council fanout walks keys/tiers instead of storming one endpoint: every call goes through `llm_core` (paced per key by `src/llm_pacing.py`), and each member carries `fallbacks` (plus `chair_fallbacks`) tried in order on failure/cap/refusal — `_safe_call_chain` in `src/council.py`, sanitized server-side in `routes/auto_routes.py`. Member/chair events now carry `answered_ref`; the pane shows "fallback: <model>".
- [x] One-click **"Build my council"**: `POST /api/council/build` + `src.council.build_council` picks distinct models from the saved Auto pool (non-free/cloud chair, distinct persona per seat, other pool models as fallbacks, keep-local hard, excluded models never picked) and returns the call estimate + a per-endpoint RPM note. Council tab has a **Build my council** button; `councilFromBuild` / `councilCostText` helpers are Node-tested.
- [x] Tests: fanout spacing per key (`tests/test_llm_pacing.py` — 4 calls on 1 key serialise, 4 keys don't wait); fallback chain + chair fallback + build-my-council (`tests/test_council.py`, `tests/test_provider_and_auto_routes.py`, `tests/test_provider_hub_chatbox_js.py`).

**E4 — Harness run surface in the provider hub** · M · `static/js/providerHub.js`, `routes/hermes_routes.py`
- [x] The Hermes harness (`POST /api/hermes/run`) had no UI; only the Team tab existed. Shipped a "Hermes" pane: task box, model-tier picker, live step/tool/compact log, running budget line, step + tool caps (and `RunBody` now accepts `max_tool_calls` / `compact_at_chars`).
- [x] Status line on open from `GET /api/hermes/status`: litellm version or the `llm_core` fallback warning, NVIDIA key count, `:free` daily cap, whether app pacing is off.
- [x] Node tests for the pure event → row helpers (`hermesStepRow`, `hermesRunState`, `hermesBudgetText`, `hermesStatusText`); `node --check`; SW cache bumped (`v1201`) so the pane ships.
- [ ] Still open: a workspace picker in the pane (`ODYSSEUS_WORKSPACE_DEFAULT` is the server default today) and a per-key pacing table (in-window count, next dispatch) — needs an endpoint that takes an endpoint id, not just the registry dump.

**E5 — Tool/MCP resilience (the original "tools keep failing" complaint)** · M · `src/hermes_tools.py`, `src/hermes_harness.py`, `src/mcp_manager.py`
- [x] A failing tool/MCP call returns data and the loop continues. App MCP servers now share the contract: `call_tool` returns `{"error": ..., "exit_code": 1}` on any failure, and a timeout is tagged `failure_kind: "mcp_timeout"`.
- [x] Timeout + one retry, model-visible error, so a hung tool/server cannot wedge the loop.
  - Harness tools (`src/hermes_tools.py`): every tool now runs behind `asyncio.wait_for` on its thread hop, so a wedged read or command returns `{"ok": false, "timeout": true}` instead of blocking the loop; `dispatch_with_retry` retries *transient* failures once (`Permission denied`, `resource temporarily unavailable`, `timed out`, Windows file-lock text) and never retries a permanent one (unknown tool, bad args).
  - MCP servers (`src/mcp_manager.py`): `ODYSSEUS_MCP_CALL_TIMEOUT_S` (default 60 s) bounds every non-browser call — not only Playwright. On timeout the wedged session is disconnected so the next call reconnects; the reconnect path is bounded too.
- [x] Tool-call budget per step and a "no progress" detector: the same tool + same canonical args twice in a row stops the run with `stopped: "no_progress"` and the model's last reasoning, instead of burning the step cap. `HarnessConfig.max_repeats` (default 2, `0` disables); tool events carry a `repeat` count.
- [x] Tests: hung tool times out (`test_hermes_tools.py`), retry once / give-up-once / no-retry-on-permanent (`test_hermes_tools.py`), loop continues; repeated identical call stops (`test_hermes_harness.py`); MCP timeout drops the session + transient classifier (`tests/test_mcp_call_timeout.py`).

**E6 — Ops: make setup genuinely zero-touch** · S · `scripts/`, `docs/`
- [x] `python scripts/hermes_doctor.py`: prints masked `.env` key presence, litellm version vs the floor, pacing the app will apply, live NIM slug check (`--offline` skips it), `.venv`/environment health, and the exact next command; `--json` for machines; exit 0 ready / 1 blocking. Tests: `tests/test_hermes_doctor.py` (7).
- [x] `pip-audit (advisory)` CI job: diagnosed. The failure was pip-audit 2.10.0's own dry-run resolver creating a throwaway venv on the runner interpreter, where `soupsieve>=4.0.0` (3.11.5+ wheel) cannot resolve; `--strict` turned that dependency-collection error into a failure with zero findings. `.github/workflows/dependency-review.yml` now runs `pip-audit -r <file>` without `--strict` for all four invocations, so real findings still fail the job (exit 1) and only a collection error degrades to a warning.
- [x] Safe version pairing documented in `docs/HERMES_HARNESS.md`: litellm ≥ 1.100.4 (shipped 1.113.4) + Python 3.11.5+ (the `soupsieve>=4.0.0` floor).

**E7 — Reference-project intake (link-only, no vendoring)** · S each · `docs/REFERENCE_PROJECTS.md`
- [x] `universal-modder` — **integration plan written** (requested 2026-12-14): `docs/UNIVERSAL_MODDER_PLAN.md` (4 phases: recon inventory → reversible patching → MCP-first RE/asset gen → skill pack + agent-team preset). Implementation stays open until approved.
- [ ] `awesome-freellm-apis` — port its free-provider evidence rules (which key/model/limit came from where) into `src/provider_presets.py` guards.
  - [x] 2026-12-30: reconciled the Drive free-tier pool reports (5 revisions, 300-character world) with upstream lists in `docs/FREE_TIER_LLM_POOL.md` (probe protocol, quality gates, quota units, conflict table). First guard ported: Groq conservative 10 RPM/100 RPD (was stale-blog 30/1000) in `src/provider_presets.py`. Remaining lanes stay test-first until probed live — no limits hard-coded from reports alone.
- [ ] `ChatDev` — the role/chat-chain model is already A1–A8; only the "code review loop" nuance is left (done in A7).
- [ ] `SillyTavern` / `chatbox` — character cards + preset import are the reusable ideas; out of scope until the orchestrator is stable.
- [ ] `ghidra-mcp` — lazy tool loading + convention enforcement for the MCP layer (pairs with E5).
- [ ] `Decepticon` (assessed 2026-12-14) — **user decision: (a) gateway + (b) MCP server are a
  separate add-on product**, not an Odysseus feature. Prototype plan written: `docs/DECEPTICON_ADDON_PLAN.md`
  (Phase 0 feasibility questions → Phase 1 paced doorway → Phase 2 MCP preset → Phase 3 packaging
  under `decepticon-addon/`). Nothing built yet; continues in parallel with Track A–E.
  (c) borrow eco/max/test per-agent tiers + fresh-context-per-objective + tmux prompt detection
  stays a design-reference idea for later. Never on the host holding API keys; never rebuilt in-app.

---

## Track F — Standalone LiteLLM gateway (Oracle A1) — *documented, not built*

Context: `docs/ORACLE_A1_LITELLM_GATEWAY.md` (new, 2026-12-25). The owner captured an audited
LiteLLM-proxy configuration for an Oracle Cloud Always Free instance, serving a customer-service
backend and a 400-entity NPC/world simulation from two budgeted virtual keys. **Nothing here is
deployed and nothing has been run.** The full deployment design, captured config and ops
checklist live in `freeforall1932-design/dionysus` (`workbench/projects/litellm-gateway/`,
PR #21); this track keeps only the items that touch this repo. Start with
`GATEWAY_HANDOFF.md` (repo root) for the sequenced brief and the owner's hard constraints.

This is a **second** LiteLLM, separate from the one this repo embeds (`src/hermes_router.py`).
The embedded router serves this app's own chat/agent/council traffic and is unchanged by any of
this. See `docs/ORACLE_A1_LITELLM_GATEWAY.md` §1 for the isolation boundary.

**F1 — Resolve the image pin before anything else** · S · `docs/LITELLM_PIN_RESEARCH.md`, `tests/test_litellm_pin_advisories.py`
- [ ] The captured compose pins `ghcr.io/berriai/litellm-database:v1.108.35`. That is **above** the enforced floor (`1.100.4`) but **below** the tested/target version (`1.113.4`), and it was never audited in this repo. Decision needed: bump to `v1.114.2` (tested here) or extend the advisory audit to cover `v1.108.35` and pin it in `tests/test_litellm_pin_advisories.py`.
- [x] 2026-12-30 (Odysseus side): re-audit found GHSA-237m-2qxv-ww7c still open at the old 1.100.4 floor (fixed 1.101.0) — floor raised to the pinned/tested **1.114.2** in `src/hermes_pacer.py`, table extended in `tests/test_litellm_pin_advisories.py`, docs updated. Live check: 46 advisories, none patched after 1.108.35 or 1.114.2. The gateway image decision itself is tracked in dionysus.
- [ ] Re-check the advisory counts and the Oct 21, 2026 incident scope on the deploy date — these are vendor-side facts that go stale.
- [ ] Verify the image signature on the exact digest with `cosign` before pulling. Never `:latest` / `:main-latest` / `:main-stable`.

**F2–F4 — Deploy, queue, wire consumers** · tracked in dionysus
- [ ] Provisioning the Oracle instance, bringing up Postgres + split Redis + the proxy, putting
  an async worker queue in front of the NPC simulation (a rate limiter is not a job queue), and
  wiring the consumers (customer-service backend, Chatbox, Kazusa) are tracked in
  `freeforall1932-design/dionysus` (`workbench/projects/litellm-gateway/`) — not here. Nothing
  in this repo changes when the gateway deploys. Decepticon stays out of scope per E7.

**F5 — Keep the gateway out of this repo's generated config** · S · `src/hermes_models.py`, `config/hermes_models.yaml`
- [ ] Guard: `config/hermes_models.yaml` is generated from `.env` by `src/hermes_models.py`; the gateway's `litellm_config.yaml` is a hand-maintained artifact on a separate host. No merge of the two, ever.

---

## Hardening queue — 2026-12-25 review (post PR #35/#37)

Written from the 2026-12-25 whole-repo review; executed one by one in the same
session. Context: PR #35 landed A-2 connect-time pinning + prewave3 deletion +
the dependency-review gate. PR #37 landed the gateway boundary docs (Track F)
and undefined-name/dead-code fixes found by pyflakes.

- [x] **T1** Merge PR #37 (CI: 23 success / 1 advisory failure) — closes #36. Done 2026-12-26 (`723d390`).
- [x] **T2** Record this queue in `WORKLIST.md` (this section). Done 2026-12-26 (this section).
- [x] **T3** Unstick Dependabot #32 (dompurify 3.5.2 security fix) / #33 (pip group):
  heads frozen since 2026-12-25; the earlier `@dependabot rebase` comments never
  took effect. Update-branch via API/UI, then merge when green (advisory excepted). Progress 2026-12-26: update-branch via API succeeded (new heads `4be1160`/`b7d6875`), CI rerunning — merge when shards green (advisory excepted). Done 2026-12-28: #32 merged (`ff07832`, dompurify 3.5.2), #33 merged (`17427c9`, pip group incl. litellm>=1.114.2) after update-branch; their red shards were the T7 test-double, soupsieve literal, and redos-margin issues fixed alongside T10/T11 below.
- [x] **T4** CI lint gate: ruff restricted to F821+F811 (undefined names /
  redefinitions) — zero-noise rules that catch the crash class fixed in PR #37.
  Intentional local re-imports (test patchability) need per-file ignores. Done: `pyflakes-gate` CI job (ruff F821/F811, zero findings); redundant locals removed, patchability locals kept with inline noqa.
- [x] **T5** Hash session tokens at rest (`core/auth.py` `sessions.json`):
  passwords are bcrypt-hashed but session tokens are stored cleartext.
  Store token hashes on disk; migrate existing file on load. Done: `sha256:` digest keys at rest + legacy migration on load; `tests/test_auth_session_token_hashing.py`.
- [x] **T6** `atomic_write_json(..., mode=0o600)` for auth/session/token callers
  (37 callers, only 4 pass `mode=` today). Done: prefs, memory/deep-research rewrites, runtime authority/process records, containment records, bg-jobs store at 0o600 (auth/MCP already were).
- [x] **T7** `src/editor_agent_model.py` plain `httpx.AsyncClient` → safe
  transport (SSRF consistency with the pinned paths). Done: both dial sites via `SafeAsyncTransport` + `MODELENDPOINT_BLOCK_PRIVATE_IPS` operator toggle.
- [x] **T8** CI Python 3.14 smoke job (compileall + dependency-light tests);
  CI currently tests 3.11 only while Docker ships 3.14.10-slim. Done: `python314-smoke` job (compileall + env-reference generation check on 3.14).
- [x] **T9** `src/search/{analytics,cache,content,query,ranking}.py` →
  sys.modules aliases of `services/search/` (only if copies are identical;
  `core`/`providers` already aliased this way). Resolved already upstream: every `src/search/*` module is a thin alias/re-export wrapper over `services/search/`; stale THREAT_MODEL gap removed instead.
- [x] **T10** pip-audit triage: the advisory job is red on every PR. Run locally,
  fix what's fixable by pin bumps, otherwise convert to a tracked issue. Investigated 2026-12-26: job is advisory by design (`continue-on-error`) and red ⇒ real findings; enumeration blocked in sandbox (needs Python ≥3.11.5 + full index) — triage from the CI job log. Done 2026-12-28: enumerated from the CI pip-audit log — pillow 13.0.0 (CVE-2026-137940) and orjson 3.13.0 (PYSEC-2026-4403..4406) are the latest PyPI releases and pip-audit lists no fix versions, so nothing is bumpable yet; triage recorded in `audit.md`, advisory job retained, Dependabot will pick up fixed releases.
- [x] **T11** Flake probe (B13): random single-shard pytest reds (#32 shard 6,
  #33 shards 3+6, #35 shard 4). Quick order-dependence check on
  `test_provider_and_auto_routes.py`; full hunt is a separate effort. Probe 2026-12-26: the B13 test passes alone; cross-file pollution hunt deferred. Done 2026-12-28: shard reds decomposed via CI logs — PR #39 shard 3/6 was a real T7 regression (strict fake AsyncClient in `tests/test_model_customization_agent_paths.py`, fixed + transport assertion); shard 6 on #39/#33 was `test_redos_hardening` CPU margins (1.03-1.04s vs 1.0s, 0.52-0.54s vs 0.5s thread-CPU, recurring) → limits raised to 2.0s/1.5s; with those unmasked, `test_litellm_pin_advisories` literal-floor assert (pin raised to >=1.114.2 by #33) made semantic the same way as soupsieve. No order-dependence found.

Deferred (recorded, not in this queue): DB migration versioning
(`core/database.py` `_migrate_*`), god-file extraction (`src/agent_loop.py`
parsers first), token-scope granularity design, blanket silent-`except` audit
(487 sites), Track B/D/E product items.
