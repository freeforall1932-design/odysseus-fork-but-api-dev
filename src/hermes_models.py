"""Hermes Lite model tiers — verified routing, auto-fill, no dead slugs.

Spec §3 tiers (all 1M context unless noted). Every slug below is the
LiteLLM ``<prefix>/<model-id>`` form; the Odysseus endpoint form is
``<base_url> + <model-id>``. ``to_litellm_deployments()`` emits the
``litellm.Router`` config; ``to_odysseus_candidates()`` emits
``(url, model, headers)`` triples for ``llm_call_async_with_fallback``.

Excluded (never configured): Mistral Large 4 (imminent deprecation),
``flux-3-image-klein``, ``nemotron-3.5-parse``, ``parakeet-tdt-0.6b``
(no hosted free endpoint), ``google/gemma-4-*:free`` (chronic 429).

Auto-fill: :func:`autofill_from_env` reads ``NVIDIA_API_KEY`` (+ ``_2..N``)
and ``OPENROUTER_API_KEY`` from ``.env``/environment and returns a ready
router config — no manual YAML editing when the task can be completed
automatically. Keys are never logged or returned in plaintext.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from src.hermes_pacer import (
    NVIDIA_MIN_INTERVAL,
    NVIDIA_RPM,
    OPENROUTER_FREE_DAILY_CAP_LOW,
    OPENROUTER_FREE_MIN_INTERVAL,
    OPENROUTER_FREE_RPM,
)

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# LiteLLM model prefixes.
NVIDIA_PREFIX = "nvidia_nim"
OPENROUTER_PREFIX = "openrouter"


@dataclass(frozen=True)
class TierModel:
    """One verified model in a tier."""

    litellm_id: str          # e.g. "nvidia_nim/moonshotai/kimi-k3.1-pro"
    model_id: str            # e.g. "moonshotai/kimi-k3.1-pro" (NIM /v1/models id)
    provider: str            # "nvidia" | "openrouter"
    tier: str                # "A" | "B" | "C"
    role: str                # human role, e.g. "Primary coding"
    context: int = 1_000_000
    supports_strict_json: bool = True
    supports_tools: bool = True
    vision: bool = False
    free: bool = False       # OpenRouter :free
    note: str = ""

    @property
    def is_free_tier(self) -> bool:
        return self.model_id.endswith(":free")

    @property
    def base_url(self) -> str:
        return NVIDIA_BASE_URL if self.provider == "nvidia" else OPENROUTER_BASE_URL


# ---------------------------------------------------------------------------
# Tier A — Primary coding, finance & complex reasoning (1M context)
# ---------------------------------------------------------------------------
TIER_A: Tuple[TierModel, ...] = (
    TierModel("nvidia_nim/moonshotai/kimi-k3.1-pro",
              "moonshotai/kimi-k3.1-pro", "nvidia", "A",
              "Primary coding / finance / complex reasoning",
              note="3T-class MoE, 1M context."),
    TierModel("nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
              "nvidia/nemotron-3-ultra-550b-a55b", "nvidia", "A",
              "Secondary text-only frontier fallback",
              supports_strict_json=False,
              note="550B/55B active, 1M context; disable strict response_format JSON schema on this endpoint."),
    TierModel("openrouter/nvidia/nemotron-3-ultra:free",
              "nvidia/nemotron-3-ultra:free", "openrouter", "A",
              "Cross-provider failover", free=True,
              note="OpenRouter :free failover."),
)

# ---------------------------------------------------------------------------
# Tier B — Multimodal vision, charts & document audits (1M context)
# ---------------------------------------------------------------------------
TIER_B: Tuple[TierModel, ...] = (
    TierModel("nvidia_nim/thinkingmachines/inkling-2-small",
              "thinkingmachines/inkling-2-small", "nvidia", "B",
              "Primary VLM", vision=True,
              note="594B/17B active; verify exact NIM namespace via /v1/models on startup."),
    TierModel("nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b",
              "nvidia/nemotron-3.5-super-vl-120b-a12b", "nvidia", "B",
              "First-party VLM workhorse", vision=True,
              note="120B/12B active, supports enable_thinking."),
    TierModel("openrouter/nvidia/nemotron-3.5-super-vl:free",
              "nvidia/nemotron-3.5-super-vl:free", "openrouter", "B",
              "Cross-provider failover", vision=True, free=True,
              note="OpenRouter :free failover."),
)

# ---------------------------------------------------------------------------
# Tier C — Fast tool-calling, structured JSON & subagent routing
# ---------------------------------------------------------------------------
TIER_C: Tuple[TierModel, ...] = (
    TierModel("nvidia_nim/thinkingmachines/inkling-2-mini",
              "thinkingmachines/inkling-2-mini", "nvidia", "C",
              "Primary fast tool-calling", vision=True,
              note="26B/5.4B active VLM with native tool calling + strict JSON schema."),
    TierModel("nvidia_nim/minimaxai/minimax-m3.1-flash",
              "minimaxai/minimax-m3.1-flash", "nvidia", "C",
              "High-throughput coding/agentic MoE backup"),
    TierModel("nvidia_nim/z-ai/glm-5-3-flash",
              "z-ai/glm-5-3-flash", "nvidia", "C",
              "Multimodal MoE backup", vision=True,
              note="320B/18B active."),
    TierModel("nvidia_nim/poolside/laguna-xs-2.1",
              "poolside/laguna-xs-2.1", "nvidia", "C",
              "Fast terminal/code iteration", context=262_144,
              note="33B MoE, 262K context."),
    TierModel("nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b",
              "nvidia/nemotron-3.5-lightning-30b-a3b", "nvidia", "C",
              "Fast router/classifier"),
    TierModel("openrouter/nvidia/nemotron-3.5-lightning:free",
              "nvidia/nemotron-3.5-lightning:free", "openrouter", "C",
              "Cross-provider fast failover", free=True,
              note="OpenRouter :free failover."),
)

ALL_TIERS: Dict[str, Tuple[TierModel, ...]] = {"A": TIER_A, "B": TIER_B, "C": TIER_C}
ALL_MODELS: Tuple[TierModel, ...] = TIER_A + TIER_B + TIER_C

EXCLUDED: Tuple[str, ...] = (
    "Mistral Large 4",
    "flux-3-image-klein",
    "nemotron-3.5-parse",
    "parakeet-tdt-0.6b",
    "google/gemma-4-*:free",
)

# Tier group names for litellm.Router (stable role names, ChatDev-style).
TIER_GROUPS: Dict[str, str] = {
    "A": "hermes-tier-a",
    "B": "hermes-tier-b",
    "C": "hermes-tier-c",
    "router": "hermes-router",
    "council": "hermes-council",
}


def is_excluded(model_id: str) -> bool:
    """True when a model id must never be configured."""
    mid = (model_id or "").strip().lower()
    if not mid:
        return True
    # Normalise display names ("Mistral Large 4") and ids ("mistral-large-4").
    norm = mid.replace("_", "-").replace(" ", "-")
    for ex in EXCLUDED:
        ex_low = ex.lower()
        if ex_low.endswith("*:free"):
            prefix = ex_low[:-6]  # strip "*:free"
            if mid.startswith(prefix):
                return True
        elif ex_low in mid or ex_low.replace(" ", "-") in norm:
            return True
    return False


# ---------------------------------------------------------------------------
# Env auto-fill
# ---------------------------------------------------------------------------

def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def nvidia_keys_from_env() -> List[str]:
    """``NVIDIA_API_KEY`` + ``NVIDIA_API_KEY_2..N`` (round-robin pool)."""
    keys: List[str] = []
    first = _env("NVIDIA_API_KEY")
    if first:
        keys.append(first)
    n = 2
    while True:
        value = _env(f"NVIDIA_API_KEY_{n}")
        if not value:
            break
        keys.append(value)
        n += 1
        if n > 16:  # sane ceiling; more keys than this is a config error
            break
    return keys


def openrouter_key_from_env() -> str:
    return _env("OPENROUTER_API_KEY")


def openrouter_daily_cap_from_env() -> int:
    """50 (< $10) or 1000 (>= $10). ``OPENROUTER_FREE_DAILY_CAP`` overrides."""
    raw = _env("OPENROUTER_FREE_DAILY_CAP")
    if raw:
        try:
            cap = int(raw)
            if cap > 0:
                return cap
        except ValueError:
            pass
    # Heuristic: a funded account sets OPENROUTER_CREDITS_USD >= 10.
    try:
        credits = float(_env("OPENROUTER_CREDITS_USD") or "0")
        if credits >= 10:
            return 1000
    except ValueError:
        pass
    return OPENROUTER_FREE_DAILY_CAP_LOW


@dataclass
class AutofillResult:
    """Everything the harness needs, built from .env with no intervention."""

    nvidia_keys: List[str] = field(default_factory=list)
    openrouter_key: str = ""
    openrouter_daily_cap: int = OPENROUTER_FREE_DAILY_CAP_LOW
    deployments: List[Dict[str, Any]] = field(default_factory=list)
    fallbacks: Dict[str, List[str]] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return bool(self.nvidia_keys or self.openrouter_key)

    def describe(self) -> Dict[str, Any]:
        """Browser-safe summary (masked keys, counts, no secrets)."""
        from src.hermes_pacer import mask_key
        return {
            "ready": self.ready,
            "nvidia_key_count": len(self.nvidia_keys),
            "nvidia_keys_masked": [mask_key(k) for k in self.nvidia_keys],
            "openrouter_configured": bool(self.openrouter_key),
            "openrouter_key_masked": mask_key(self.openrouter_key),
            "openrouter_daily_cap": self.openrouter_daily_cap,
            "deployment_count": len(self.deployments),
            "groups": sorted({d.get("model_name", "") for d in self.deployments}),
            "notes": self.notes,
        }


def build_deployments(nvidia_keys: List[str], openrouter_key: str = "",
                      openrouter_daily_cap: int = OPENROUTER_FREE_DAILY_CAP_LOW,
                      *, tiers: Tuple[str, ...] = ("A", "B", "C")) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
    """Build litellm.Router deployments + fallback chains.

    One deployment per (tier model, key). NVIDIA keys round-robin via
    separate deployments with ``rpm``/``max_parallel_requests`` set per
    deployment; OpenRouter ``:free`` deployments get ``num_retries=0`` so a
    429 never burns daily quota. Fallbacks are separate dicts (LiteLLM only
    honours the first key of a multi-key fallback dict — proven in the kit
    audit, kept here).
    """
    deployments: List[Dict[str, Any]] = []
    fallbacks: Dict[str, List[str]] = {}
    notes: List[str] = []

    for tier in tiers:
        models = ALL_TIERS.get(tier, ())
        group = TIER_GROUPS[tier]
        chain: List[str] = []
        for m in models:
            if is_excluded(m.model_id):
                notes.append(f"skipped excluded {m.model_id}")
                continue
            if m.provider == "nvidia":
                if not nvidia_keys:
                    notes.append(f"no NVIDIA key — skipped {m.litellm_id}")
                    continue
                for i, key in enumerate(nvidia_keys):
                    dep_id = f"{group}-{m.model_id.split('/')[-1]}-k{i + 1}"
                    deployments.append({
                        "model_name": group,
                        "litellm_params": {
                            "model": f"openai/{m.model_id}",
                            "api_base": NVIDIA_BASE_URL,
                            "api_key": key,
                            "rpm": NVIDIA_RPM,
                            "max_parallel_requests": 1,
                            "num_retries": 0,
                        },
                        "model_info": {"id": dep_id, "hermes_tier": tier,
                                       "role": m.role, "context": m.context,
                                       "tier": "free"},
                    })
                    chain.append(dep_id)
            else:  # openrouter :free
                if not openrouter_key:
                    notes.append(f"no OpenRouter key — skipped {m.litellm_id}")
                    continue
                dep_id = f"{group}-{m.model_id.split('/')[-1]}-or"
                deployments.append({
                    "model_name": group,
                    "litellm_params": {
                        "model": f"openai/{m.model_id}",
                        "api_base": OPENROUTER_BASE_URL,
                        "api_key": openrouter_key,
                        "rpm": OPENROUTER_FREE_RPM,
                        # Native daily ceiling, enforced by
                        # optional_pre_call_checks=["enforce_model_rate_limits"].
                        # `rpd`/`tpd` are otherwise only routing metadata; the
                        # pacer's daily_cap stays as the second line of defence.
                        "rpd": openrouter_daily_cap,
                        "daily_reset_time": "00:00",
                        "max_parallel_requests": 1,
                        "num_retries": 0,  # :free — a 429 must not burn daily quota
                    },
                    # `tier` is a LiteLLM-reserved key (only free|paid are
                    # valid); the Hermes tier lives in `hermes_tier`.
                    "model_info": {"id": dep_id, "hermes_tier": tier,
                                   "role": m.role, "context": m.context,
                                   "tier": "free",
                                   "daily_cap": openrouter_daily_cap},
                })
                chain.append(dep_id)
        if chain:
            # Separate one-key dicts per fallback step (LiteLLM quirk).
            fallbacks[group] = chain

    # Router group: Tier C lightning first (fast classifier), then Tier A.
    router_chain = [d["model_info"]["id"] for d in deployments
                    if d["model_name"] == TIER_GROUPS["C"]]
    if router_chain:
        fallbacks[TIER_GROUPS["router"]] = router_chain[:3]

    return deployments, fallbacks


def autofill_from_env(*, tiers: Tuple[str, ...] = ("A", "B", "C")) -> AutofillResult:
    """Build a ready router config from .env — zero manual steps."""
    nvidia_keys = nvidia_keys_from_env()
    or_key = openrouter_key_from_env()
    cap = openrouter_daily_cap_from_env()
    deployments, fallbacks = build_deployments(nvidia_keys, or_key, cap, tiers=tiers)
    notes: List[str] = []
    if not nvidia_keys and not or_key:
        notes.append("No NVIDIA_API_KEY or OPENROUTER_API_KEY in .env — "
                     "add one to enable the Hermes harness (see .env.example).")
    elif not nvidia_keys:
        notes.append("OpenRouter :free only — NVIDIA tiers skipped.")
    elif not or_key:
        notes.append("NVIDIA only — OpenRouter :free failovers skipped.")
    return AutofillResult(nvidia_keys=nvidia_keys, openrouter_key=or_key,
                          openrouter_daily_cap=cap, deployments=deployments,
                          fallbacks=fallbacks, notes=notes)


def to_odysseus_candidates(tier: str, nvidia_keys: List[str],
                           openrouter_key: str = "") -> List[Tuple[str, str, Dict[str, str]]]:
    """``(url, model, headers)`` triples for ``llm_call_async_with_fallback``.

    Order = tier order (primary first). Headers carry the bearer key; the
    key-pool rotation in ``llm_core`` handles 429/401 rotation on top.
    """
    out: List[Tuple[str, str, Dict[str, str]]] = []
    for m in ALL_TIERS.get(tier, ()):
        if is_excluded(m.model_id):
            continue
        if m.provider == "nvidia":
            for key in nvidia_keys:
                out.append((NVIDIA_BASE_URL, m.model_id,
                            {"Authorization": f"Bearer {key}"}))
        elif openrouter_key:
            out.append((OPENROUTER_BASE_URL, m.model_id,
                        {"Authorization": f"Bearer {openrouter_key}"}))
    return out


# ---------------------------------------------------------------------------
# NIM slug validation (live /v1/models)
# ---------------------------------------------------------------------------

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9\-_./:]*$", re.I)


def validate_slug(model_id: str) -> Tuple[bool, str]:
    """Cheap static check: non-empty, no whitespace, no excluded model."""
    mid = (model_id or "").strip()
    if not mid:
        return False, "empty model id"
    if any(c.isspace() for c in mid):
        return False, "model id contains whitespace"
    if not _SLUG_RE.match(mid):
        return False, "model id has illegal characters"
    if is_excluded(mid):
        return False, "excluded model (see EXCLUDED)"
    return True, ""


def filter_live_models(wanted: List[str], live_ids: List[str]) -> Tuple[List[str], List[str]]:
    """Split ``wanted`` into (present, missing) against a live ``/v1/models`` list.

    NIM namespaces drift (e.g. ``thinkingmachines/inkling-2-small``); the
    router calls this on startup and warns — never silently drops — a slug
    that is not in the live list.
    """
    live = {x.strip() for x in live_ids if x and x.strip()}
    present = [w for w in wanted if w in live]
    missing = [w for w in wanted if w not in live]
    return present, missing
