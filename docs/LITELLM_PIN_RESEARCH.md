# Which LiteLLM pin is better for *our* goal?

**Question from the brief:** pin `litellm>=1.82.9`, explicitly avoiding the compromised
`1.82.7`/`1.82.8` releases. **Question from the operator:** which pin is actually better for
"a working multi-API orchestrator and council"?

Short answer: **`>=1.114.2` (pinned/tested floor, what the branch ships)** — the earlier
`>=1.100.4` recommendation below was superseded 2026-12-30 when a re-audit found
GHSA-237m-2qxv-ww7c (fixed in 1.101.0) still open at 1.100.4; see \u00a72 correction.
Our own pacer is *not* redundant with LiteLLM's limit handling. Evidence below,
checked 2026-12-14 and re-checked 2026-12-30.

---

## 1. The 1.82.9 floor was never installable

| Fact | Evidence |
|---|---|
| `1.82.7` (10:39 UTC) and `1.82.8` (10:52 UTC) were published on 2026-03-24 by "TeamPCP" after the LiteLLM PyPI token was stolen through a compromised Trivy CI step. | LiteLLM security update, Snyk, Endor Labs, The Hacker News [1–5](../docs/REFERENCE_PROJECTS.md) |
| `1.82.7` embedded a base64 payload in `litellm/proxy/proxy_server.py` (fires on import of the proxy). `1.82.8` added `litellm_init.pth`, which fires **on every Python interpreter start** in that environment. Credential harvester + `~/.config/sysmon` backdoor + Kubernetes lateral movement. | Endor Labs, The Hacker News |
| PyPI quarantined the whole `litellm` project the same afternoon and **removed both malicious versions**. | Snyk, Cycode |
| PyPI has **no** `1.82.7`, `1.82.8`, `1.82.9` or `1.82.10`. The 1.82 line ends at `1.82.6` (2026-03-22); the next release is `1.83.0` (2026-03-31). | `https://pypi.org/pypi/litellm/json` release list, checked locally |
| Therefore `litellm>=1.82.9` can never resolve to `1.82.9`; it silently means "1.83.0 or newer". | same |

Consequence: the *intent* of the floor was sound (skip the poisoned builds), but the number is
not a version you can audit, and `>=` makes the effective floor whatever happens to be next.
**Safe rule: pin to a version that exists, and never allow `1.82.7`/`1.82.8` even if a mirror
still serves them.** The branch keeps both: `LITELLM_COMPROMISED = ("1.82.7", "1.82.8")` is
rejected before any range check.

## 2. The floor also admitted 20 open advisories

Audited `1.82.9` and its successors against the GitHub advisory database
(`gh api advisories?ecosystem=pip&affects=litellm`, 45 advisories). Counting how many are still
open at each version:

| Version | Open advisories | Worst |
|---|---|---|
| `1.82.9` (the brief's floor) | **20** | 4 critical — SSTI in `/prompts/test` (GHSA-6wvf-77m9-58rm), MCP auth bypass (GHSA-7488-6r32-c95q), Skills-archive path traversal write, credential-exfiltrating SSRF |
| `1.83.7` | 12 | 1 critical |
| `1.84.0` | 3 | 1 high |
| `1.88.6` | 1 | high — local file read via `vertex_ai_credentials` |
| `1.96.2` | 1 | high — privilege escalation via salt-key reuse, fixed `1.100.4` |
| `1.100.4` | ~~0~~ **1 (corrected 2026-12-30)** | high — semantic-cache cross-tenant responses (GHSA-237m-2qxv-ww7c), fixed `1.101.0`; missed by the 2026-12-14 snapshot |
| `1.113.4` | 0 | — |
| **`1.114.2` (pinned/tested floor)** | **0** | — (also skips every GHSA-7hp6 backport window in 1.101–1.103) |
| `1.116.0` (latest stable, 2026-12-29) | 0 | — not yet exercised by this repo's e2e suite |

So the branch's `LITELLM_MIN_SAFE_VERSION` is now **`"1.114.2"`**, aligned with the
`requirements.txt` pin rather than the oldest clean release, and `litellm_version_ok()`
refuses anything below it plus the two compromised builds.
`tests/test_litellm_pin_advisories.py` pins that table offline, so the next advisory
forces a deliberate decision instead of a silent drift.

## 3. Why not just pin the newest (1.113.4)?

Because a pin is a *compatibility* decision as much as a security one, and `1.100.4` is where
this codebase's evidence lives:

- `tests/test_hermes_router_e2e.py` and the local `.venv` run on **1.113.4**, so "latest works"
  is verified for the router path.
- `1.100.4` is verified only by advisory data, not by our test suite. It is the *floor*, not the
  *recommendation*.
- LiteLLM's 1.10x–1.11x line moved fast (queue-size knobs, router-rust steps, `itpm`/`otpm`,
  `rpd`/`tpd`). Pin the floor low enough to install on a stale Windows box, then let
  `pip install -U` land on latest where the tests run.

**Recommendation (updated 2026-12-30):** `litellm>=1.114.2` as the enforced floor
(shipped in `requirements.txt` and `hermes-lite-harness/requirements.txt`), with the
compromise blocklist permanent. `1.116.0` is advisory-clean but untested here — bump
only with an e2e run.

## 4. Is our pacer redundant with `litellm.Router`? (partly — and that changes Track B)

Checked the installed `litellm` 1.113.4 source and docs:

| Need | LiteLLM native | Our code today | Verdict |
|---|---|---|---|
| Reject a deployment at its RPM before dispatch | `rpm` + `optional_pre_call_checks=["enforce_model_rate_limits"]` → 429 raised *before* the provider call | `KeyPacer` sliding 60 s window | **Native exists; we are not using it.** |
| Hard daily ceiling for `:free` (50 / 1,000 req per UTC day) | `rpd` + `daily_reset_time` in `litellm_params`, same enforcement check | `PacerConfig.daily_cap` | **Native exists; we are not using it.** |
| Per-deployment concurrency cap | `max_parallel_requests` (in-process semaphore) | `PacerConfig.max_parallel` | Redundant. |
| Take a failing deployment out of rotation | `allowed_fails`, `allowed_fails_policy`, `cooldown_time`, Retry-After aware | pacer cooldowns in `key_pool` (app path) | Redundant for the router path. |
| **Spacing dispatches in time** (≥1.60 s NIM, ≥3.40 s `:free`) | **nothing** — no min-interval anywhere | `KeyPacer` monotonic min-interval | **We are the only source of this. This is the 429 killer.** |
| No retry on `:free` | `num_retries=0` (Router default is **2**) | passed explicitly | Keep explicit. |
| Cross-process correctness | Redis for cooldowns/counters | in-process only | Out of scope (single-user app). |

Two surprises worth acting on:

1. **`enforce_model_rate_limits` is off unless requested.** With only `rpm` set (our current
   config), LiteLLM uses `rpm` as a *routing weight*, not a hard limit. Our pacer is currently
   the only hard limiter.
2. **`max_parallel_requests` queues overflow indefinitely** in 1.113.4 (the queue-size knobs
   are newer than this build). Under a jitter storm, requests pile up rather than failing —
   which is exactly the "requests just hang / tools fail" symptom from the Hermes app.

So the right architecture is **layered, not duplicated**:

- LiteLLM enforces what it does natively and well: `rpd`/`daily_reset_time` for the `:free`
  daily cap, `enforce_model_rate_limits` for hard RPM, cooldowns, `num_retries=0`.
- The pacer keeps the one thing LiteLLM cannot do: **monotonic minimum spacing per key**, which
  is what stops a burst from ever reaching a provider's sliding window in the first place.
- The app path (`llm_core` + `key_pool`) keeps the pacer, because it has no Router at all.

That split is Track E1 in `WORKLIST.md` — **the first half has shipped**: every OpenRouter
`:free` deployment now carries `rpd` + `daily_reset_time: "00:00"`, the Router is built with
`optional_pre_call_checks=["enforce_model_rate_limits"]` and `num_retries=0`, and
`GET /api/hermes/status` reports it under `hard_limits`. The pacer keeps the min-interval.

**A second LiteLLM, outside this repo.** The owner is standing up a standalone LiteLLM proxy
on Oracle Cloud Always Free for a customer-service backend and a 400-entity NPC simulation
(`docs/ORACLE_A1_LITELLM_GATEWAY.md`, Track F). It runs LiteLLM *without* the app's pacer in
front of it, so the layering above inverts there: LiteLLM's own limit handling is the only
thing enforcing the caps, and `enforce_model_rate_limits` becomes load-bearing rather than
belt-and-braces. Its captured image tag `v1.108.35` sits **above** the `1.100.4` floor but
**below** the tested `1.113.4` — see Track F1 for the pin decision before it is deployed.

---
[1–5] The advisory/incident sources are summarised in `docs/REFERENCE_PROJECTS.md` and were
read on 2026-12-14: docs.litellm.ai/blog/security-update-march-2026,
snyk.io/blog/poisoned-security-scanner-backdooring-litellm,
endorlabs.com/learn/teampcp-isnt-done, thehackernews.com/2026/03/teampcp-backdoors-litellm-versions,
cycode.com/blog/lite-llm-supply-chain-attack.
