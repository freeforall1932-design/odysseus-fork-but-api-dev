# Hermes Lite harness (standalone)

Lightweight, self-hosted Python agent harness for **Windows 11 / Python 3.11+**
powered by **LiteLLM** (`litellm.Router` embedded in-process, with optional
OpenAI-compatible local gateway mode). Orchestrates multi-step tool-calling
loops without triggering upstream `HTTP 429` rate limits or burning daily
free-tier request quotas.

> Inside Odysseus the same code lives in `src/hermes_*.py` and is wired to
> `POST /api/hermes/run` + `POST /api/team/run`. This folder is the
> standalone twin for use without Odysseus (Hermes app, ChatDev, SillyTavern).

## Quick start (auto-fill)

```bat
cd hermes-lite-harness
copy .env.example .env
:: fill in NVIDIA_API_KEY / OPENROUTER_API_KEY
pip install -r requirements.txt
python verify_harness.py
```

No manual YAML: `models_config.yaml` is generated from `.env` by
`src/hermes_models.py` (`autofill_from_env()`).

## Hard limits (non-negotiable)

| Pool | RPM | Pacer | Retries |
|---|---|---|---|
| NVIDIA NIM (`nvidia_nim/<id>`) | 38 | ≥ 1.60s/key, `max_parallel=1` | — |
| OpenRouter `:free` (`openrouter/<id>`) | 18 | ≥ 3.40s, `max_parallel=1` | `num_retries=0` |

`:free` daily cap: 50 req/UTC day (< $10) or 1,000 (≥ $10). Failed/429 calls
count — the pacer refuses *before* dispatch so a 429 never burns quota.

## Tiers

- **A** — `moonshotai/kimi-k3.1-pro` → `nemotron-3-ultra-550b-a55b` → `nemotron-3-ultra:free`
- **B** — `inkling-2-small` → `nemotron-3.5-super-vl-120b-a12b` → `nemotron-3.5-super-vl:free`
- **C** — `inkling-2-mini` → `minimax-m3.1-flash` → `glm-5-3-flash` → `laguna-xs-2.1` → `nemotron-3.5-lightning-30b-a3b` → `nemotron-3.5-lightning:free`

Excluded: Mistral Large 4, `flux-3-image-klein`, `nemotron-3.5-parse`,
`parakeet-tdt-0.6b`, `google/gemma-4-*:free`.

## Files

| File | What it does |
|---|---|
| `.env.example` | `NVIDIA_API_KEY`, `NVIDIA_API_KEY_2`, `OPENROUTER_API_KEY` |
| `requirements.txt` | `litellm>=1.100.4`, `openai`, `pydantic`, `python-dotenv`, `rich`, `pytest` |
| `models_config.yaml` | Deployment groups, per-key rpm caps, cooldowns, fallback chains |
| `pacer.py` | Thread/async-safe monotonic token-bucket / min-interval limiter per key |
| `models.py` | Tier catalogue, `EXCLUDED` list, `autofill_from_env()`, deployment builder |
| `pii.py` | Pre-dispatch regex PII scrubber (keys, tokens, email, card, SSN) |
| `router_client.py` | Wraps `litellm.Router` + pre-call pacer + live NIM `/v1/models` slug validator |
| `tools.py` | Sandboxed workspace tools (`read_file`, `write_file`, `edit_patch`, `run_cmd`, `list_dir`) |
| `harness.py` | ReAct/tool-calling loop (`max_parallel_subagents=1`, rolling state, compaction) |
| `tls_compat.py` | Honours `LLM_CA_BUNDLE` / `LLM_INSECURE_SKIP_VERIFY` without Odysseus |
| `llm_core_compat.py` | Clear error where Odysseus would fall back to `src.llm_core` |
| `verify_harness.py` | Deterministic self-test (pacer timing, 429 failover, tool loop) |

> These files are **generated** from the in-app modules by
> `python scripts/sync_hermes_standalone.py` (run from the repo root). Never
> edit the copies here — edit `src/hermes_*.py`, then re-run the sync. The
> "sync standalone twin" job in CI fails if they drift (`--check`).

Security pin: `litellm>=1.114.2` — never `1.82.7`/`1.82.8` (compromised
2026-03-24), and not the `1.82.9` floor either (20 open advisories,
4 critical). `1.100.4` still admitted GHSA-237m-2qxv-ww7c (fixed 1.101.0).
Keys load strictly from `.env` (`python-dotenv`). PII scrubber on by default
for `:free` endpoints (both free pools may log/train on inputs).
