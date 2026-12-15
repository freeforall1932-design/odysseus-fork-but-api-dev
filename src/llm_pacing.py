"""Provider-aware dispatch spacing for the app's own LLM path (Track E2).

The Hermes router paces every dispatch through ``src/hermes_pacer.py``. The
chat/agent path (``src/llm_core.py`` + ``src/key_pool.py``) has cooldowns but no
minimum spacing, so a burst of turns can still hit a provider's sliding window
and come back ``429`` — the same failure mode the harness was built to avoid.

This module gives that path the same law without changing what a key *is*:

* only providers with a **published or clearly unusable** rate limit are paced
  (OpenRouter ``:free`` 3.40 s / 18 RPM / daily cap, NVIDIA NIM 1.60 s / 38 RPM,
  Groq 2.00 s / 30 RPM / 1,000 per day). Everything else — local models, paid
  endpoints, unknown hosts — is untouched, so the app never gains latency it
  cannot justify.
* pacing is **per key**, so a pool of three keys is three times faster, and a
  single-key endpoint simply waits its turn.
* an optional model selector (OpenRouter ``:free`` only) stops an expensive
  model from spending the shared daily budget on a background job.
* every failure mode is swallowed: a broken pacer must slow nothing down and
  break nothing. ``ODYSSEUS_LLM_PACING=0`` disables it entirely.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Dict, Optional, Tuple

from src.hermes_pacer import (
    KeyPacer,
    PacerConfig,
    get_pacer,
    key_fingerprint,
    nvidia_config,
    openrouter_free_config,
)

logger = logging.getLogger(__name__)

#: Hostname suffix -> pacer config factory. Longest suffix wins.
_PACED_HOSTS: Tuple[Tuple[str, Any], ...] = (
    ("openrouter.ai", lambda: openrouter_free_config(_openrouter_daily_cap())),
    ("integrate.api.nvidia.com", nvidia_config),
    ("api.groq.com", lambda: PacerConfig(rpm=30, min_interval=2.0,
                                         max_parallel=1, daily_cap=1000)),
)

#: Appended to OpenRouter free dispatches so a spent budget does not turn a
#: background job into a hard failure (the router then walks its fallbacks).
_MODEL_SUFFIX = ":free"

_ENV_TOGGLE = "ODYSSEUS_LLM_PACING"
_ENV_DAILY_CAP = "ODYSSEUS_OPENROUTER_DAILY_CAP"
_ENV_MODEL_SELECTOR = "ODYSSEUS_OPENROUTER_MODEL_SELECTOR"


def _truthy(value: Any, default: bool = True) -> bool:
    """Parse a boolean env value; unset/blank falls back to ``default``."""
    if value is None:
        return default
    text = str(value).strip().lower()
    if not text:
        return default
    return text not in {"0", "false", "no", "off"}


def pacing_enabled() -> bool:
    """Pacing is on unless explicitly disabled."""
    return _truthy(os.environ.get(_ENV_TOGGLE), True)


def model_selector_enabled() -> bool:
    """Only touch the model name when the operator asked for it."""
    return _truthy(os.environ.get(_ENV_MODEL_SELECTOR), False)


def _openrouter_daily_cap() -> int:
    raw = os.environ.get(_ENV_DAILY_CAP, "")
    try:
        cap = int(str(raw).strip())
    except (TypeError, ValueError):
        return 50
    return cap if cap > 0 else 50


def _host_of(url: str) -> str:
    text = str(url or "").strip().lower()
    if not text:
        return ""
    if "://" in text:
        text = text.split("://", 1)[1]
    return text.split("/", 1)[0].split("?", 1)[0]


def pacer_config_for(url: str) -> Optional[PacerConfig]:
    """Pacer config for a URL, or ``None`` when the host must not be paced."""
    host = _host_of(url)
    if not host:
        return None
    # Strip a port before suffix matching (``localhost:11434``).
    hostname = host.split(":", 1)[0]
    for suffix, factory in _PACED_HOSTS:
        if hostname == suffix or hostname.endswith("." + suffix):
            try:
                return factory()
            except Exception:  # pragma: no cover - defensive
                return None
    return None


def is_paced_url(url: str) -> bool:
    return pacer_config_for(url) is not None


def is_openrouter_free(url: str, model: str) -> bool:
    """True for an OpenRouter ``:free`` model on an OpenRouter URL."""
    hostname = _host_of(url).split(":", 1)[0]
    if not (hostname == "openrouter.ai" or hostname.endswith(".openrouter.ai")):
        return False
    return str(model or "").strip().lower().endswith(_MODEL_SUFFIX)


def openrouter_free_model_available(model: str) -> bool:
    """Best-effort: is this OpenRouter model id already a ``:free`` one?"""
    return str(model or "").strip().lower().endswith(_MODEL_SUFFIX)


def effective_model(url: str, model: str,
                    workload: Optional[str] = None) -> str:
    """Model name to dispatch, after the optional OpenRouter free selector.

    Off by default. When ``ODYSSEUS_OPENROUTER_MODEL_SELECTOR=1`` and the
    endpoint is OpenRouter with a paid/priced model, background workloads get
    the ``:free`` variant so they cannot spend the operator's credits. Foreground
    turns are never rewritten.
    """
    if not model_selector_enabled():
        return model
    if str(workload or "foreground").strip().lower() == "foreground":
        return model
    hostname = _host_of(url).split(":", 1)[0]
    if not (hostname == "openrouter.ai" or hostname.endswith(".openrouter.ai")):
        return model
    if openrouter_free_model_available(model):
        return model
    return f"{model}{_MODEL_SUFFIX}"


def _bearer_of(headers: Optional[Dict[str, str]]) -> Optional[str]:
    """The credential inside an outgoing header set (mirrors key_pool)."""
    if not headers:
        return None
    lowered = {str(k).lower(): v for k, v in headers.items()}
    bearer = lowered.get("authorization") or ""
    if isinstance(bearer, str) and bearer.lower().startswith("bearer "):
        return bearer[7:].strip() or None
    for name in ("x-api-key", "api-key"):
        value = lowered.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def pacer_for(url: str, headers: Optional[Dict[str, str]],
              *, model: str = "") -> Optional[KeyPacer]:
    """The shared pacer for this (url, key), or ``None`` when not paced."""
    if not pacing_enabled():
        return None
    config = pacer_config_for(url)
    if config is None:
        return None
    token = _bearer_of(headers)
    if not token:
        # Local or keyless endpoints are never paced; a keyed host without a
        # credential will fail on its own and does not need a slot.
        return None
    fp = key_fingerprint(token)
    if not fp:
        return None
    try:
        return get_pacer(token, config, label=f"{_host_of(url)}:{model}"[:80])
    except Exception:  # pragma: no cover - defensive
        logger.debug("pacer lookup failed", exc_info=True)
        return None


async def pace_async(url: str, headers: Optional[Dict[str, str]],
                     *, model: str = "") -> float:
    """Wait until this (url, key) may dispatch. Returns seconds waited.

    Never raises: if pacing itself fails, the dispatch proceeds.
    """
    pacer = pacer_for(url, headers, model=model)
    if pacer is None:
        return 0.0
    try:
        return await pacer.acquire_async()
    except Exception as exc:
        # A refusal here means the daily budget is spent. Surface it as a plain
        # exception type the caller already understands rather than a surprise.
        from src.hermes_pacer import DailyCapExceeded

        if isinstance(exc, DailyCapExceeded):
            raise
        logger.debug("pacing failed (%s); dispatching unpaced", type(exc).__name__)
        return 0.0


def describe(url: str, headers: Optional[Dict[str, str]],
             *, model: str = "") -> Dict[str, Any]:
    """Browser-safe pacing state for the status/debug surfaces."""
    config = pacer_config_for(url)
    pacer = pacer_for(url, headers, model=model)
    if config is None or pacer is None:
        return {"paced": False, "host": _host_of(url), "reason": "not a paced host"}
    info = pacer.describe()
    return {
        "paced": True,
        "host": _host_of(url),
        "rpm": info["rpm"],
        "min_interval": info["min_interval"],
        "in_window_60s": info["in_window_60s"],
        "day_used": info["day_used"],
        "daily_cap": info["daily_cap"],
        "total_waited_seconds": info["total_waited_seconds"],
    }
