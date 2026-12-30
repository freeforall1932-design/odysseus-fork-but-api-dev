# Free-tier LLM pool — evidence rules for Odysseus (synthesis, 2026-12-30)

How the free-provider research in Google Drive (the five `Pasted content*.txt`
reports for the 300-named-character simulated world, all dated 2026-12-30),
the repo audits, and fresh upstream lists were reconciled into rules this
codebase can safely use. Companion to `docs/HERMES_HARNESS.md` (the paced
NVIDIA/OpenRouter tiers) and Track E7 in `WORKLIST.md`.

## Verdict on the Drive pasted reports

**High value as a research seed, medium value as a spec — do not hard-code
its numbers.** The five files are successive revisions of the same report
(Rev 2 → Rev 2-final → Rev 3 build-ready → re-verified final, 21–45 KB each,
~80% duplicated). The architecture and evidence discipline are the valuable
part; individual lane limits conflict *between revisions* and with outside
lists, so every number below is treated as a probe starting point, not a
constant.

| Conflict | Revisions / sources disagree | Adopted Odysseus rule |
|---|---|---|
| Groq free limits | Reports + LiteLLM-adjacent lists: official console docs **10 RPM / 100 RPD / 8K TPM / 200K TPD**; older lists (e.g. ClawLabsAI, checked 2026-10-22) still say 30 RPM / 1,000 RPD | **Plan conservative 10/100.** `src/provider_presets.py` groq guard lowered 30/1000 → 10/100 (2026-12-30). Verify on the org limits page before raising. |
| OpenRouter `:free` | 50 RPD free vs 1,000 RPD after a one-time ≥$10 purchase | 50 RPD is the free-only planning number (already `OPENROUTER_FREE_DAILY_CAP_LOW`); the $10 unlock is out of scope for free-only pools |
| Runcrate GLM-5.3 | Rev 2: free weekly lane → re-verified Rev 4: **removed from free 2026-12-09** | Treat as gone; watchlist only |
| Cloudflare Workers AI | Rev 2: voice models paid-excluded → utility only. Rev 4: add as lane (10K neurons/day) | **Unresolved — test-first.** Neurons ≠ requests; no preset until a bootstrap probe passes the voice gate. Needs account-id templating a preset cannot express today |
| ElectronHub / earn-to-spend | "$0.25/wk credits" vs Neutrinos earned currency 10/day | Excluded (earned-currency rule, same as AI Horde kudos / Pollinations Pollen) |
| Google AI Studio per-model RPM/RPD | No longer published; community probes ~20 RPD/project vs older 500–1,500 RPD claims | Never plan on unpublished numbers. Google = Decisions/embeddings lane in the reports; act-call RPD must be probed per project |

## Rules adopted (evidence discipline)

1. **Probe protocol before any lane is trusted** (from the reports, adopted
   as policy): `GET /v1/models` to confirm the slug still exists → one cheap
   request recording latency and `x-ratelimit-*` / `retry-after` → persist
   *observed* limits in lane config. Trust order: official console >
   dated verified list > blog. Catalogs rotate (the reports note NIM free
   list ≠ NIM catalog; Kilo catalog lags reality) — a listed model is not a
   free model. This extends the existing `free_evidence` guard fields in
   `src/provider_presets.py`; limits are **guards to pace by**, never
   entitlements to spend up to blindly.
2. **Quality gates for voice/roleplay lanes:** EQ-Bench Creative Writing v3
   Elo ≥ **1368.5** (gemma-4-31b-it anchor) as the floor; EQ-Bench 4
   “Yielding” lower = holds persona (anti-sycophancy signal, banding not
   hard reject). **Flash-variant warning:** a scored parent does not clear
   its flash/lite/mini shrink (reports: GLM-4.7 = 1413.7 but GLM-4.7-Flash
   = 1138.5). Untraceable stealth slugs are dropped — same posture as
   `EXCLUDED` in `src/hermes_models.py`.
3. **Quota is modelled in its native unit**, because caps are not fungible:
   Google = per-project, Groq = per-org, NIM = per-key-global (~40 RPM,
   corroborates the Hermes pacer constants), OVH/Kilo = per-IP,
   Runcrate = per-workspace. Multi-key pools (one lane, several keys/projects)
   are the legitimate scaling axis; no account farming.
4. **Same-band failover only, explicit model IDs.** No opaque auto-routers
   (`openrouter/free`, `kilo-auto`) for voice — pin slugs so the quality
   gate is enforceable. This matches the Hermes tier design (pinned
   NIM/OpenRouter slugs, `num_retries=0` on `:free`).
5. **Event-driven scheduling is the target shape** for any world/NPC consumer
   (per-character `next_wake`; “sleep 8h” = zero calls; Decisions-style APIs
   only for genuine binary forks). Odysseus today has `src/task_scheduler.py`
   + cron-style tasks, **not** a `next_wake` world loop — that remains a
   future consumer-side design (the NPC sim lives downstream of the gateway),
   recorded here so the pool rules above are ready for it. It is *not*
   implemented by this change.

## LiteLLM-side additions worth knowing (standalone proxy, not embedded)

Upstream docs (checked 2026-12-30) now spell out proxy mechanics the
embedded Odysseus `Router` does not need but the standalone gateway does:

- Rate/budget counters are shared across workers **only via Redis**;
  without it each worker enforces the full limit. (Why the Dionysus
  split-Redis design — cache vs `noeviction` state — matters.)
- `fail_closed_rate_limit_enforcement` / `fail_closed_budget_enforcement`:
  reject with 503 instead of silently over-admitting when Redis/DB spend
  verification is unavailable. Right default for hard customer caps.
- Multiple budget windows per key (e.g. $/day **and** $/month),
  per-model limits, and `throttle_on_budget_exceeded` — note throttling
  deliberately lets spend pass the cap at reduced rate, so keep it **off**
  wherever the cap is a hard ceiling.
- Budgets need Postgres; a key with no `max_budget` has no cap at all, and
  unset `budget_duration` never resets.

None of this changes the embedded router: Odysseus keeps its own monotonic
min-interval pacer (`src/hermes_pacer.py`), which LiteLLM has no equivalent
for (Track E1).

## What this change does / does not do

Does: conservative Groq guard in `src/provider_presets.py`; this synthesis
doc. Does **not**: add new provider presets or hard-code any lane limit
from the Drive reports (Cloudflare, Mistral Experiment, Kilo, Vaaya,
Requesty stay *test-first candidates* until a bootstrap probe with a real
key passes gates 1–2 above). A future `scripts/free_lane_probe.py`
implementing rule 1 is the natural next step.
