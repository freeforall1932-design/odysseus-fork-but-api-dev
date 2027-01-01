# Odysseus improvement review — 2027-01-01

Scope: whole repository at branch `arena/ad007235-odysseus-fork-but-api-dev`
(upstream sync merged in `73689073`; native-install work in `7c76af35`).
Ordered highest-value first. Each item names the file and why it matters;
status is **FIXED** (landed here), **OPEN** (recommended, not done), or
**VERIFY** (needs an environment this sandbox lacks).

## Verification summary and environment limits

- `python .github/scripts/upstream_sync.py --check-only` → **29/29 pass**.
- `npm ci` → clean against downstream pins (dompurify 3.5.2, playwright 1.66.1,
  bombadil ^0.9.0, acorn 8.19.2). `node --version` v22.22.3.
- Targeted pytest batches (`.venv`, Python **3.11.2**): llm_core family
  **609 passed**; browser/tool-policy **147 + 157 = 304 passed**; authority
  **327 passed**; key_pool/Hermes/provider routes **~212 passed**; port/mcp/
  pace **162 + 10 passed** after fixes. Full suite not run end-to-end.
- App boot **diagnostic** (sandbox Python 3.11.2 shimmed against the 3.11.5
  hard floor — diagnostic only, not a supported runtime): startup completes;
  `/api/providers/presets` and `/api/auto/pool` answer `401 {"error":"Setup
  required"}` — correct first-run behavior.
- **Environment limits (not merge defects):**
  - Python here is 3.11.2; the repo hard-requires ≥ 3.11.5 (`app.py:26`).
    `tests/test_settings_sidebar_build_provenance.py` fails with `SystemExit`
    on import for the same reason.
  - `soupsieve>=4.1.6` requires Python ≥ 3.11.5; installed here with
    `--ignore-requires-python`. It mis-tokenizes at runtime (can't compile
    `details.research-trace`), so
    `tests/test_security_regressions.py::test_visual_report_escapes_request_category`
    fails inside `bs4`/`soupsieve` — deterministic, repo-independent, expected
    to pass on ≥ 3.11.5.
  - Playwright browser downloads are unreachable (host not allowed), so the
    CSS computed-style snapshot was **not** re-run; the baseline was taken from
    upstream. `npm ci` works, browser install does not.
  - `files.pythonhosted.org` IS reachable; `release-assets.githubusercontent.com`
    is not (no gitleaks binary, no uv-managed CPython downloads).

---

## 1. Prioritized improvements

### FIXED in this change (verified)

1. **Beginner native install did not exist and the docs pointed at the wrong
   port.** `setup.py`/`app.py` bind `APP_PORT` (default 7011), but every native
   doc/launcher said 7000, pip failed cryptically on Debian 12, and the
   hash-pinned pip/certifi bootstrap (required after the Oct 2026 eMudhra CA
   incident) was documented but never wired into any install path.
   → New `install.sh` (preflight ≥ 3.11.5 with a friendly message, venv,
   `requirements-bootstrap.txt` hash-pinned refresh *before* other downloads,
   advisory CA-trust check, `.env`, DB + one-time admin password);
   `website/setup.md` native flow rewritten around `./install.sh`;
   `setup.py` prints the real entrypoint/URL; `CONTRIBUTING.md`,
   `launch-windows.ps1`, `.env.example`, integration guides, MCP pasteback
   placeholder and `scripts/odysseus-webhook` aligned to 7011;
   `tests/test_native_port_defaults.py` pins it all.
   *Why:* this was the user-facing first-run experience; it was broken three
   different ways at once.
2. **OAuth redirect fallback pointed at a dead port.** `src/mcp_oauth.py`
   defaulted `OAUTH_REDIRECT_BASE_URL` fallback to `http://localhost:7000`;
   `companion/pairing.py:default_port()`, `src/constants.py`, `src/tools/_common.py`
   and `routes/email/email_routes.py` similar → fresh installs produce OAuth
   callbacks nothing answers and wrong companion pairing URLs.
   → Defaults unified to 7011; `tests/test_mcp_oauth.py` now asserts 7011
   (it previously pinned the wrong 7000); consistency test added.
3. **Docker published `APP_PORT` but never told the container.** Any custom
   `APP_PORT=…` broke browser-facing URLs (OAuth/MCP, companion pairing)
   while internal loopback stayed on `--port 7000`.
   → `docker-compose.yml` passes `APP_PORT` through with a comment; Docker
   contexts intentionally keep internal 7000 (`internal_api_base()` prefers
   uvicorn's `--port`).
4. **Upstream made local endpoints stream by default; downstream tests pinned
   the old code path.** `llm_call_async(stream=None)` now routes local/managed
   hosts through the SSE collector (`src/llm_core.py` ~3757–3830), so 5 tests
   failed with a 503 cooldown instead of the intended non-stream semantics.
   → `tests/test_llm_core_b8_rotation.py` and `test_llm_core_pacing_wiring.py`
   pin `stream=False` (testing non-stream behavior as written, not weakening
   assertions); **new** `test_local_stream_is_not_paced` covers the now-default
   local stream path's pacing pre-check (`src/llm_core.py:3591` `is_paced_url`).
5. **`tests/test_stt_optional_requirements.py` collection-errored** (upstream
   deleted `services/stt/`). → Rebuilt as upstream's test + downstream
   soupsieve-floor regex; passing.
6. **`tests/test_tls_overrides_scope.py` asserted `verify=` at the wrong call
   site** — the editor pins TLS via `SafeAsyncTransport(verify=…)`
   (`src/url_safety.py:628`, `src/editor_agent_model.py`), not at the client.
   → Test rewritten to assert the bundle flows through the transport; passing.
7. **`tests/.shard_durations.json`** keyed a deleted file
   (`tests/test_jeff_decision.py` → `tests/test_ajax_jev_decision.py`) → shard
   weighting silently degraded. → Renamed.
8. **pytest-asyncio fixture loop scope unset** → deprecation warning now,
   hard error later. → `asyncio_default_fixture_loop_scope = "function"` in
   `pyproject.toml`.
9. **Frontend precache drift** — `static/js/settings/integrations/forms/mcp.js`
   changed without bumping `static/sw.js` `CACHE_NAME`. → Bumped to
   `odysseus-v1228-pr40-editor-precache` (repo's own rule).
10. **Port drift pinned at the top of the tree:** `sw.js`/docs/cache and the
    new consistency test travel together, so #1–#3 can't silently regress.
11. **Stale spec** `specs/shell-mcp.md` referenced the 7000 default. → 7011.
12. **`website/configuration-reference.md`** regenerated during the sync
    (169 vars); docs verified consistent with merged env surface.
13. **Upstream sync itself** — 895 commits / 1557 files merged (`73689073`);
    35 conflicted paths resolved under the downstream manifest rules; flagged
    restore: upstream's gated legacy `private_browser` path kept
    (see OPEN-G); downstream keeps its side of `tool_parsing.py` deletions
    (upstream now strips XML-declared spans inline).

### OPEN — recommended, highest value first

**A. Decide the local-default streaming contract explicitly.**
`src/llm_core.py:llm_call_async` (~3757): every local chat call now rides the
SSE collector; the 200-with-error-body rotation exists on *both* paths but the
failure envelope differs (HTTPException, not a response object). Any caller
duck-typing non-stream retry semantics changed behavior silently in the merge.
*Do:* add a canary matrix test over `stream=None` on local URLs asserting the
documented retry/rotation outcome; or document `ODYSSEUS_MANAGED_STREAM=0` as
the opt-out; either way, put it in the changelog for the sync.

**B. Import-time configuration side effects.** `src/mcp_oauth.py:~44`
computes `_REDIRECT_BASE`/`REDIRECT_URI` at import; `src/tools/_common.py:25`
computes `_INTERNAL_BASE = internal_api_base()` at import. In a long-lived
process the environment is frozen at import; tests must monkeypatch *before*
import. *Do:* make both lazy (functions with a cached value); deletes a class
of stale-config bugs and most of the test_mcp_oauth import gymnastics.

**C. No deterministic HTTP/SSE recording for provider-error taxonomies.** All
LLM tests hand-stub transports (`fake_post`, `_FakeResp`); no `respx`/VCR-style
fixture library exists in `requirements-dev.txt`. The highest-risk code in the
repo (rotation, cooldown, mid-stream error injection, `_provider_stream_error_status`
at `src/llm_core.py:6665`) deserves recorded, replayable fixtures — opencode
ships `packages/http-recorder` + `packages/simulation` for exactly this.
*Do:* introduce recorded fixtures for 401/402/429/503/200-error/mid-stream-error
and wire them into `upstream_sync.py --check-only`.

**D. CA-trust enforcement is advisory on native installs.** This sandbox's
system bundle (`/etc/ssl/certs/ca-certificates.crt`) *currently* contains
affected eMudhra roots (`AAA Certificate Services`, `emSign ECC Root CA - G3`)
— verified with `scripts/check_ca_trust.py --system --python`. Docker/Node are
covered (`Dockerfile:90` `NODE_OPTIONS=--use-openssl-ca`; tls-trust.md covers
overrides and gRPC). Native users rely on the OS vendor shipping the fix.
*Do:* keep the `install.sh` check advisory but print the exact remediation;
consider a `--strict` mode for CI; extend the docs to state plainly that
`apt update` is not guaranteed to remove these roots yet.

**E. CSS computed-style snapshot not re-run post-merge.**
`tests/css_snapshot/baseline.json` was taken from upstream; downstream CSS
delta was judged non-overlapping but **never executed** (browser downloads
unreachable here). Upstream rewrote large parts of `static/index.html` and
`chat.js`. *Do:* CI must run `pytest tests/css_snapshot` against this merge
**before** it ships; do **not** `--write-baseline` until a human confirms the
rendering is correct.

**F. Consolidate the three "who may act" systems.** (1) exact-approval
authority (resource identity), (2) API-token/tool authority
(`src/api_token_capabilities.py`), (3) legacy `security_context.decision_for`.
Overlapping gates mean overlapping fixes and audit sprawl (see
`ALLOWED_CALLERS` in `tests/test_tls_overrides_scope.py`). opencode solves this
once, as a permission service with persisted decisions (see §2).

**G. Legacy `private_browser` path is on by default.**
`src/tool_execution.py:1628` — `ODYSSEUS_PRIVATE_BROWSER_LEGACY` defaults to
`1`. It is gated (live owner chat, full access, no delegated/inherited
authority, no exact-approval hook, policy decision allowing) — but it ships
upstream's fail-open default and keeps the 83 KB `web_tools_prewave3.py`
legacy payload alive. It is **absent from `THREAT_MODEL.md` Known Gaps**.
*Do:* default to off (or delete after one release), and/or document the gate
in Known Gaps.

**H. `configuration-reference.md` drift has no CI gate.**
`website/configuration-reference.md` is generated
(`scripts/generate_env_reference.py`) but no workflow regenerates-or-diffs it;
the sync had to regenerate it by hand. *Do:* CI job: run the generator, fail on
non-empty diff.

**I. Native install path has zero CI coverage.** `install.sh` (this change) is
linted only by `bash -n`; the Dockerfile is heavily guarded but nothing runs
`./install.sh` on a clean runner. *Do:* add a shellcheck + `--help` smoke job,
and a clean Ubuntu 24.04 (`python3.12`) install smoke on self-hosted or
`ubuntu-latest` when network rules allow.

**J. `tests/.shard_durations.json` can silently rot again.** Fixed one stale
key here; keys are not validated against collected tests anywhere.
*Do:* 5-line CI check (or collection-time assertion) that every key exists on
disk.

**K. 169 env vars, no startup validation.** A typo'd boolean silently takes the
default; `website/configuration-reference.md` documents them but nothing
enforces them at boot. opencode validates `opencode.json` at startup with a
schema and reports *all* errors (see §2). *Do:* a `Settings` model validating
known `ODYSSEUS_*`/`APP_*`/etc. vars with grouped error output; warn-only for
unknown keys to avoid breaking deployments.

**L. 783 hand-written `fetch(` call sites in `static/js/`.** No generated
client, no OpenAPI artifact; request/response shapes duplicated per call site
→ drifts exactly like the 7000/7011 port did. *Do:* generate a typed TS client
from FastAPI's `/openapi.json` (opencode: protocol → generated client, §2).
Highest-leverage frontend DX fix available.

**M. Event-sourced session/agent runtime.** Chat sessions are SQLite rows with
ad-hoc poll loops (`src/bg_monitor.py`, `src/task_scheduler.py`). Harness V2
(`backend/agent/*`) already moves this way, but there is no durable event log
+ projector; replays/audits re-derive state. opencode's `SessionRunner` +
`event.ts`/`projector.ts` + `bus.ts` is the proven shape (see §2).
**N. `settings_sidebar` provenance test is un-runnable on py<3.11.5** — by
design (`app.py:26`). Documented in CONTRIBUTING; nothing to fix in-repo
beyond keeping the hard floor, which install.sh now preflights before pip
can fail cryptically.

Also note: `ROADMAP.md` "Modularization and maintainability" aligns with
OPEN-B/F/L/M — worth cross-linking these items there.

---

## 2. Studying opencode — what transfers to Odysseus

Source studied: `github.com/anomalyco/opencode` (redirect of `sst/opencode`),
branch `dev` — tree of 20 983 paths, README install docs, the public DeepWiki
architecture pages (informational), and the install script. No code was copied.

### 2.1 What it actually is

A **Bun + Cargo monorepo** (40+ packages) organized as:

| Layer | Packages | Role |
|---|---|---|
| Protocol | `packages/protocol`, `packages/schema`, `packages/SDK` | Effect `HttpApi` contract, shared schemas, **generated clients** (effect/promise/solid) + `openapi.json` |
| Core | `packages/core` | Domain logic as **Effect services** (`Context.Service` + `Layer`): session orchestration, permissions, plugins, config |
| Server | `packages/server` | HTTP handlers for the protocol; streaming; workerd-compatible |
| Clients | `packages/tui`, `packages/desktop`, `packages/cli` | Presentation; all go through the generated client |
| Testing | `packages/simulation`, `packages/http-recorder` | Recorded-HTTP simulation of provider/agent runs |
| Build | Turbo + Bun `catalog:` pins | One lockfile, pinned toolchain |

Signature internal shapes (file-level, from the tree):

- **Durable session events + projectors.** `packages/core/src/session/event.ts`,
  `message-updater.ts`, `projector.ts`; schema in `packages/schema`
  (`session-event.ts`, `event-manifest.ts`); internal broadcast via
  `packages/core/src/bus.ts`. State = replay of events into SQLite (Drizzle
  ORM, `packages/core/src/database/database.ts`).
- **SessionRunner drain loop** — `packages/core/src/session/runner/{llm,step,to-llm-message,publish-stream-event}.ts`,
  with `inbox.ts` (queued prompts) and `doorbell.ts` (background wake) replacing
  ad-hoc polling.
- **Permissions as a service** — `packages/core/src/permission/{policy,saved,sql}.ts`:
  interactive questions, auto-approve **saved rulesets** persisted in SQLite,
  multi-client approval (desktop + TUI + web decide on one pending prompt).
- **Config cascade with schema validation** — `opencode.json(c)` discovered by
  walking up from the project dir + global config dir + `.opencode/`; schema
  validated at load with **all errors reported**; V1→V2 migration built in;
  `CONFIG_CONTENT` env escape hatch.
- **Plugin system** — `packages/plugin` (SDK) + `packages/plugins/*` with a
  manifest and permissions, installed/authorized uniformly.
- **Install** — `curl | bash` script: `--version`, `--binary`, `--no-modify-path`,
  PATH management, checksum-verified download. Single project, many frontends.

### 2.2 Why it matters for Odysseus

Odysseus is a **Python/FastAPI + vanilla-JS** app; opencode is TS/Effect. The
transferable asset is *architecture and process*, not code:

1. **One protocol, generated clients.** opencode proves it end-to-end: protocol →
   `openapi.json` → effect/promise/solid clients → every frontend compiles
   against types instead of guessing. Odysseus has 783 untyped `fetch` call
   sites and zero OpenAPI artifact checks. Adopting the *shape* (FastAPI already
   emits `/openapi.json`) closes the whole class of drift bugs — the 7000/7011
   port drift in this very review is a specimen: three independent literals,
   one wrong default, all found by grep, not by a type system.
2. **Durable events → projectors.** Odysseus's agent runs (`backend/agent/*`,
   `AgentTeamRun`/`AgentTeamStep` tables) restart from polling loops and
   best-effort reconstruction. A small durable event log per run (append-only
   JSONL or a `agent_run_events` table) + a projector into the existing tables
   gives: deterministic resume after crash, replay for debugging, and an audit
   trail the permission system can anchor to. This is exactly opencode's
   `session-log`/`projector` model, sized to one agent loop.
3. **Config with all-errors validation.** opencode fails fast listing every
   config error. Odysseus's ~169 env vars are read ad hoc; a bad `APP_BIND`
   or a typo'd `ODYSSEUS_…` silently falls back. A `pydantic` Settings model
   in `core/config.py` at boot (warn-only for unknown keys) is a day of work
   with outsized beginner value.
4. **Permissions as a policy service with saved decisions.** Odysseus has
   exact-approval, API-token authority and legacy policy checks. opencode's
   `permission/{policy,saved,sql}` is the consolidation target: one service,
   persisted `(subject, action, resource, decision)` rows, one approval UX.
5. **Recorded-HTTP testing.** opencode's `http-recorder` makes provider-facing
   behavior replayable. Odysseus hand-stubs `httpx` per test — fine for units,
   hopeless for *mid-stream SSE error* replays and quota-body taxonomies.
   (See OPEN-C.)
6. **Install UX.** opencode's installer is the bar Odysseus now meets with
   `install.sh` (preflight, idempotent, hash-pinned bootstrap, one-time admin
   password). What Odysseus *doesn't* yet copy: the checksum-pinned single
   artifact and versioned installs (`--version`). Reasonable Phase-4 item for
   a PyInstaller-style binary later — not needed for Docker-first shipping.
7. **Turbo/catalog discipline** → analog is already present: pinned
   `requirements*.txt`, hash-pinned bootstrap, `package-lock.json`,
   `.shard_durations.json`. Keep; add the consistency test that landed here.

### 2.3 What **not** to adopt

- Effect-TS itself — no Python parity target; pydantic + typed exceptions +
  explicit dependency passing capture 80 % of the value.
- The Bun monorepo + `catalog:` machinery — Python/NPM split is fine as-is.
- workerd/edge compatibility — irrelevant to this deployment.
- opencode's managed-inference business layer — Odysseus is self-host-first.
- A rewrite. Everything above lands incrementally behind existing seams
  (Harness V2, `core/middleware`, exact-approval authority).

### 2.4 Suggested adoption phases (Odysseus-sized)

| Phase | Item | Anchor paths | Effort |
|---|---|---|---|
| 1 | Lazy config (kill import-time env reads) | `src/mcp_oauth.py`, `src/tools/_common.py`, `core/middleware.py` | days |
| 1 | OpenAPI → generated TS client + `openapi.json` CI diff check | `routes/*`, `static/js/` (783 sites) | 1–2 weeks |
| 1 | Settings validation at boot (all errors listed, warn-only unknowns) | new `core/settings.py`, `app.py` | days |
| 2 | Recorded SSE/HTTP fixtures + provider-error matrix | `tests/fixtures/provider_*`, `tests/test_llm_core_*` | 1 week |
| 2 | Permission service unification with persisted decisions | `core/`, `src/exact_approval.py`, `src/api_token_capabilities.py`, `THREAT_MODEL.md` | 2–3 weeks |
| 3 | Durable agent-run events + projector + doorbell for Harness V2 | `backend/agent/*`, `core/database.py`, `src/bg_monitor.py` | weeks |
| 4 | Plugin manifest shared by MCP/skills/integrations | `mcp_servers/*`, `skills`, `integrations/*` | weeks |

---

## 3. Beginner install — status and how to verify

**What landed (this branch, `7c76af35`):**

- `install.sh` — one command: Python ≥ 3.11.5 preflight with a friendly
  Debian-12/Ubuntu-22.04 explanation and uv fallback; `venv/`; hash-pinned
  `requirements-bootstrap.txt` (pip 26.3 + certifi 2026.10.23, SHA-256 verified)
  **before** any other downloads; advisory `scripts/check_ca_trust.py` pass;
  `requirements.txt` (`--dev` adds dev tools, `--optional` adds OCR/PDF);
  `.env` copied from `.env.example`; `setup.py` non-interactive admin creation
  (one-time password written `0600`, removed after first login/password change).
- Docs: `website/setup.md` (native flow is now the one-liner; Windows + macOS
  sections aligned), `CONTRIBUTING.md`, `README.md` (unchanged — still
  Docker-first, link to setup guide), `specs/shell-mcp.md`.
- Port defaults unified on **7011**; Docker passes `APP_PORT` into the
  container (browser-facing URLs) while internal traffic stays on uvicorn's
  `--port 7000` via `internal_api_base()`.
- Regression guard: `tests/test_native_port_defaults.py` (10 tests).

**Verified here:** preflight failure message (3.11.2) is clean; bootstrap step
verified from a fresh venv against files.pythonhosted.org (pip 23.0.1 → 26.3,
certifi 2026.10.23, hashes verified); `bash -n`; 162 targeted tests pass;
`install.sh` re-run is idempotent; first-run boot probe serves the expected
`401 Setup required`.

**Not verified here (environment, not code):** the full ≥ 3.11.5 path — this
sandbox has no compliant interpreter and cannot download one (release-asset
host blocked; Debian 12 ships 3.11.2; uv cannot install CPython). **CI or a
clean ≥ 3.12 box must run `./install.sh` once** to validate the whole flow;
`pip install -r requirements.txt` on 3.11.2 fails *by design* at soupsieve
(floor is intentional). Also unverified: CSS snapshot (browser downloads
blocked) and the frontend e2e suites.

**Known-next improvements** (from §1): OPEN-I (CI coverage for the native
path), OPEN-K (settings validation), OPEN-L (generated client), plus promoting
`./install.sh` next to the Docker command in `README.md` §Quick Start.

---

## Commits in this review

| Commit | Content |
|---|---|
| `73689073` | Merge upstream `63875932c6` (895 commits, 1557 files; 35 conflicted paths resolved) + sync log + TLS/STT/test fixes |
| `7c76af35` | Native one-command install + 7011 port unification + pytest-asyncio config + shard-durations + pacing stream test + `sw.js` v1228 |
| this commit | `tests/test_native_port_defaults.py` (10 tests), AirPlay doc wording, this review |
