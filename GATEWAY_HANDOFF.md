# Gateway handoff — the standalone Oracle A1 LiteLLM gateway

**Read this first for Track F.** Pickup brief for the gateway work recorded in `WORKLIST.md`
Track F: what exists, what does not, what to do next, and the owner's hard constraints.
Adapted cherry-pick from the prepared drop-in in `freeforall1932-design/dionysus` PR #21
(`workbench/projects/litellm-gateway/`), 2026-12-25.

**Status:** *documented, not built.* Nothing has been deployed or run.

---

## 0. Where this came from

The owner captured an audited LiteLLM-proxy configuration for an Oracle Cloud Always Free
instance (`VM.Standard.A1.Flex`, 2 ARM OCPUs / 12 GB), serving a **customer-service backend**
and a **400-entity NPC/world simulation**. It is recorded in this repo as
`docs/ORACLE_A1_LITELLM_GATEWAY.md` — §1 the isolation boundary, §2 the pin decision — with a
pointer paragraph in `docs/LITELLM_PIN_RESEARCH.md` and the work items in `WORKLIST.md`
**Track F**.

**Do not merge the two LiteLLMs.** `config/hermes_models.yaml` is *generated* from `.env` by
`src/hermes_models.py`; the gateway's `litellm_config.yaml` is hand-maintained on a separate
host. Merging them is the easy mistake and it is forbidden (Track F5).

## 1. What exists and what does not

| | |
|---|---|
| **Exists** | the boundary/pin note (`docs/ORACLE_A1_LITELLM_GATEWAY.md`), the pin paragraph, Track F (F1/F5 here), this brief, README nav links |
| **Does not exist** | the deployed stack, the running proxy, the virtual keys, the worker queue, any consumer wiring, any test |

The full deployment design, captured `litellm_config.yaml`, deploy bundle and constraint
linter live in `dionysus` (§6) — they are the source to edit; this repo holds only the parts
that touch its own LiteLLM story (embedded router, key pool, pacer, pin policy).

## 2. Do this next — Track F, in order

**F1 — Resolve the image pin** *(first; blocks F2)* · here
- Decide `v1.114.2` (tested here) vs auditing `v1.108.35` in
  `tests/test_litellm_pin_advisories.py`. Re-check advisory counts and the Oct 21, 2026
  incident scope on the deploy date; verify the `cosign` signature on the exact digest.
  Never `:latest` / `:main-latest` / `:main-stable`.

**F2–F4 — Deploy, queue, wire consumers** · tracked in dionysus
- Provision the A1 Flex (confirm an `arm64` build), bring up Postgres 16 + split Redis
  (`redis-cache` `allkeys-lru` / `redis-state` `noeviction`+AOF) + proxy on `127.0.0.1`
  bindings, wait for `/health/readiness`, create both virtual keys and exercise the caps;
  daily off-VM `pg_dump`, `LITELLM_SALT_KEY` backed up off-host.
- Put an async worker queue in front of the NPC simulation — a rate limiter is not a job
  queue; LiteLLM `429`s at the cap.
- Wire consumers (customer-service backend; Chatbox via Track D; Kazusa — owner decision,
  that fork has no owner commits yet). Decepticon stays out of scope per E7.

**F5 — Keep the gateway out of the generated config** *(standing guard)* · here
- No merge of the two LiteLLMs, ever.

## 3. The owner's hard constraints — do not re-propose these

Decisions from the owner's architecture report, not suggestions:

- **Video compute is cloud-only** (no local-GPU encoding path).
- **Two accounts, kept separate** (personal vs business) — account-ban risk, not throughput.
  Commercial customer-service traffic on the Oracle host; personal side on residential IP.
- **Official org constructs**: project-scoped keys; the Gemini key restricted to
  `generativelanguage.googleapis.com`.
- **Fall back to a different provider on `429`** — never a duplicate account, never a
  Google-hosted OpenRouter mirror (hence the direct-OpenAI `fallback-model`).
- **Never a floating image tag**; **active model slugs only**
  (`gemini/gemini-3.5-flash-lite`, `openai/gpt-4.1-mini` — `gemini-2.5-flash` was deprecated
  2026-12-01; do not resurrect it).
- **Off-VM backups**: daily `pg_dump`; salt key backed up separately from the database.

Do not re-propose: local-GPU encoding, Oracle/GitHub-Actions CPU paired with a cloud GPU,
GitHub Actions free runners for encoding, or a datacenter VPN/rotating-IP proxy for
multi-key evasion.

## 4. Verify before you claim anything

- `tests/test_litellm_pin_advisories.py` — the pin floor (`1.114.2`); CI runs it.
- `tests/test_hermes_router_e2e.py` — live router path against a stub at the pinned litellm floor.
- Doc guards are out of scope for these files: `tests/test_frontend_architecture_doc_links.py`
  scans only `docs/frontend-architecture/`; `tests/test_docs_no_orphan_images.py` covers only
  `website/` and `assets/branding/` (and these docs contain no images).
- **This fork merges to `main`** (upstream's `dev` convention in `CONTRIBUTING.md` does not
  apply here). Runtime changes require execution evidence, not just a green CI badge.

## 5. Not verified — do not claim otherwise

- **Nothing is deployed.** No Oracle instance, no Docker daemon, no provider key, no LiteLLM
  process ran. The stack has never been started — no claim that it boots or that the
  virtual-key endpoints behave as documented.
- **Model slugs, `v1.108.35` advisory counts and the Oct 21, 2026 incident scope are dated
  vendor facts** — re-check them on the deploy date. Oracle Always Free specs (2 OCPU /
  12 GB / 200 GB) are as captured, not re-verified.

## 6. Where the source lives

`freeforall1932-design/dionysus` → `workbench/projects/litellm-gateway/`:

- `Oracle A1 LiteLLM + Redis + Postgres Configuration (v2).md` — the owner's source design;
- `deploy/` — the VM bundle (`docker-compose.yml`, `litellm_config.yaml`, `.env.example`,
  `virtual_keys.json`), byte-identical to the source doc's fenced blocks;
- `tools/lint_gateway.py` — offline constraint linter (pinned image, split-Redis eviction
  policies, Postgres mandatory, `enforce_model_rate_limits`, cross-provider fallback,
  combined-RPM tier check) with 43 tests. It checks the *shape and rules*; it never proves
  the stack runs;
- `MIGRATION.md` — the landing-spot survey for this repo.

The two-repo survey that placed this work here is
`workbench/research/repo-benefit-audit-2026-12-25.md` in dionysus.
