"""Hermes router — LiteLLM ``Router`` in-process + pacer + slug validator.

Wraps ``litellm.Router`` (embedded, no separate proxy process) with:

* pre-call pacer (``hermes_pacer``): ``rpm``/``max_parallel_requests=1``/
  monotonic min-interval per key, daily-cap refusal for ``:free``;
* live NIM ``/v1/models`` slug validator on startup (warn, never drop);
* PII scrubber hook before every dispatch (``hermes_pii``);
* ``num_retries=0`` on ``:free`` deployments (a 429 must not burn quota);
* graceful fallback to Odysseus ``llm_core`` when litellm is missing or
  below the security pin (``>= LITELLM_MIN_SAFE_VERSION``, 1.114.2; never
  the compromised 1.82.7/1.82.8, and not the 1.82.9 floor either).

Optional OpenAI-compatible local gateway mode: :func:`serve_gateway`
starts ``litellm proxy``-style serving on ``127.0.0.1:4000`` by default
(localhost only — put TLS/a reverse proxy in front before any wider bind)
so other tools (Hermes app, ChatDev, SillyTavern) can point at
one paced doorway instead of hammering providers directly. The rendered
config references keys as ``os.environ/…`` and is deleted on exit; it
never contains plaintext provider keys.

All keys come from ``.env`` via ``hermes_models.autofill_from_env()`` —
auto-fill, no manual YAML when the task can be completed automatically.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import os
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

from src.hermes_models import (
    NVIDIA_BASE_URL,
    OPENROUTER_BASE_URL,
    TIER_GROUPS,
    autofill_from_env,
    filter_live_models,
    validate_slug,
)
from src.hermes_pacer import (
    LITELLM_MIN_SAFE_VERSION,
    DailyCapExceeded,
    get_pacer,
    litellm_version_ok,
    nvidia_config,
    openrouter_free_config,
)
from src.hermes_pii import scrub_enabled, scrub_messages

logger = logging.getLogger(__name__)

#: Pre-call checks that turn the per-deployment limits into hard refusals.
#: ``enforce_model_rate_limits`` is the one that matters here: it enforces
#: ``rpm``/``tpm``/``rpd``/``tpd`` before dispatch instead of treating them as
#: routing weights. Kept in a tuple so tests and the status endpoint agree.
PRECALL_CHECKS = ("enforce_model_rate_limits",)


def _litellm():
    """Import litellm or return None (never raise at import time)."""
    try:
        import litellm  # type: ignore
        return litellm
    except Exception:
        return None


def _litellm_version(mod=None) -> Optional[str]:
    """Installed litellm version, or ``None`` when it cannot be determined.

    litellm lazily resolves attributes, so ``litellm.__version__`` raises on
    recent releases; importlib metadata is the reliable source.
    """
    mod = mod if mod is not None else _litellm()
    if mod is None:
        return None
    try:
        return str(getattr(mod, "__version__"))
    except Exception:
        pass
    try:
        from importlib.metadata import version as _dist_version
        return _dist_version("litellm")
    except Exception:
        return None


def litellm_status() -> Dict[str, Any]:
    """Browser-safe litellm availability + version pin check."""
    mod = _litellm()
    if mod is None:
        return {"installed": False, "version": None, "ok": False,
                "reason": "litellm not installed; Odysseus llm_core fallback active"}
    version = _litellm_version(mod)
    ok = litellm_version_ok(version)
    return {"installed": True, "version": version, "ok": ok,
            f"reason": "" if ok else f"litellm {version} below security pin "
                f">={LITELLM_MIN_SAFE_VERSION}; llm_core fallback active"}


class HermesRouter:
    """Paced multi-tier router. Safe to construct with no keys (degrades)."""

    def __init__(self, *, autofill: bool = True, tiers: tuple = ("A", "B", "C")):
        self._autofill = autofill_from_env(tiers=tiers) if autofill else None
        self._router = None
        self._router_error: str = ""
        self._live_checked: bool = False
        self._live_missing: List[str] = []
        if self._autofill and self._autofill.deployments:
            self._build_router()

    # -- construction -----------------------------------------------------
    def _build_router(self) -> None:
        mod = _litellm()
        status = litellm_status()
        if mod is None or not status["ok"]:
            self._router_error = status["reason"]
            logger.info("hermes router: %s", status["reason"])
            return
        assert self._autofill is not None
        try:
            from litellm import Router  # type: ignore
            self._router = Router(
                model_list=self._autofill.deployments,
                fallbacks=self._autofill.fallbacks,
                routing_strategy="simple-shuffle",
                # Router default is 2; a retry on a :free deployment spends a
                # daily unit for nothing, so retries stay off at the router too.
                num_retries=0,
                # Without this, `rpm`/`rpd` are only routing weights — LiteLLM
                # never refuses a dispatch. With it, a spent RPM/RPD raises
                # before the provider call (so it cannot cool the deployment or
                # burn quota) and the fallback chain takes over.
                optional_pre_call_checks=list(PRECALL_CHECKS),
            )
        except Exception as exc:  # pragma: no cover - defensive
            self._router_error = f"Router build failed ({type(exc).__name__})"
            logger.warning("hermes router build failed: %s", exc)

    @property
    def autofill(self):
        return self._autofill

    @property
    def router(self):
        return self._router

    @property
    def degraded(self) -> bool:
        """True when litellm is unavailable and llm_core is the executor."""
        return self._router is None

    # -- slug validation --------------------------------------------------
    async def validate_live_slugs(self, *, timeout: float = 10.0) -> Dict[str, Any]:
        """Fetch NIM ``/v1/models`` and warn about missing slugs.

        Never raises; returns ``{"checked": bool, "missing": [...]}``.
        Skipped (``checked=False``) when no NVIDIA key is configured.
        """
        if self._live_checked:
            return {"checked": True, "missing": self._live_missing}
        self._live_checked = True
        if not self._autofill or not self._autofill.nvidia_keys:
            return {"checked": False, "missing": [], "reason": "no NVIDIA key"}
        wanted = sorted({d["litellm_params"]["model"].removeprefix("openai/")
                         for d in self._autofill.deployments
                         if d["litellm_params"].get("api_base") == NVIDIA_BASE_URL})
        try:
            import httpx  # type: ignore
            from src.tls_overrides import llm_verify
            headers = {"Authorization": f"Bearer {self._autofill.nvidia_keys[0]}"}
            async with httpx.AsyncClient(timeout=timeout, verify=llm_verify(),
                                         follow_redirects=False) as client:
                resp = await client.get(f"{NVIDIA_BASE_URL}/models", headers=headers)
                resp.raise_for_status()
                data = resp.json()
            live_ids = [m.get("id", "") for m in (data.get("data") or []) if isinstance(m, dict)]
            _, missing = filter_live_models(wanted, live_ids)
            self._live_missing = missing
            if missing:
                logger.warning("hermes router: NIM slugs not in /v1/models: %s", missing)
            return {"checked": True, "missing": missing, "live_count": len(live_ids)}
        except Exception as exc:
            logger.warning("hermes router: live slug check failed (%s)", type(exc).__name__)
            return {"checked": False, "missing": [], "reason": type(exc).__name__}

    # -- pacing -----------------------------------------------------------
    def _deployment_keys(self, model_name: str) -> List[str]:
        """API keys behind a routing group, in deployment order (deduped)."""
        if not self._autofill:
            return []
        seen: List[str] = []
        for dep in self._autofill.deployments:
            if dep.get("model_name") != model_name:
                continue
            key = dep.get("litellm_params", {}).get("api_key", "")
            if key and key not in seen:
                seen.append(key)
        return seen

    def _pacer_for(self, api_key: str, *, free: bool) -> Any:
        """Pacer matching the key's provider (NVIDIA NIM vs OpenRouter :free)."""
        if free:
            cap = self._autofill.openrouter_daily_cap if self._autofill else 50
            return get_pacer(api_key, openrouter_free_config(cap))
        return get_pacer(api_key, nvidia_config())

    async def _pace(self, model_name: str, api_key: str) -> None:
        """Pace before dispatch.

        Every key behind the group is paced, because LiteLLM's shuffle can
        pick any of them; ``:free`` keys use the OpenRouter limits. Pacing is
        the whole point of the harness, so a refusal here (e.g. daily cap)
        propagates and the caller fails over instead of retrying.
        """
        if not api_key:
            return
        free = False
        if self._autofill:
            for dep in self._autofill.deployments:
                params = dep.get("litellm_params", {})
                if params.get("api_key") == api_key:
                    free = params.get("api_base") == OPENROUTER_BASE_URL
                    break
        pacer = self._pacer_for(api_key, free=free)
        await pacer.acquire_async()

    # -- completion -------------------------------------------------------
    async def complete(self, model_name: str, messages: List[Dict],
                       *, temperature: float = 0.7, max_tokens: int = 2000,
                       tools: Optional[List[Dict]] = None,
                       owner: Optional[str] = None) -> str:
        """One paced completion. Raises on hard failure (caller fails over).

        PII scrub runs first; the pacer runs before dispatch so a capped
        ``:free`` key fails over instead of burning a 429.
        """
        if scrub_enabled():
            messages, _counts = scrub_messages(messages)
        for api_key in self._deployment_keys(model_name):
            await self._pace(model_name, api_key)

        if self._router is not None:
            kwargs: Dict[str, Any] = {"model": model_name, "messages": messages,
                                      "temperature": temperature, "max_tokens": max_tokens}
            if tools:
                kwargs["tools"] = tools
            resp = await self._router.acompletion(**kwargs)
            return _response_text(resp)

        # Degraded path: Odysseus llm_core (key pool + fallback chain).
        return await self._complete_via_llm_core(model_name, messages,
                                                 temperature=temperature,
                                                 max_tokens=max_tokens, owner=owner)

    async def _complete_via_llm_core(self, model_name: str, messages: List[Dict],
                                     *, temperature: float, max_tokens: int,
                                     owner: Optional[str]) -> str:
        from src.hermes_models import to_odysseus_candidates
        from src.llm_core import llm_call_async_with_fallback

        tier = next((t for t, g in TIER_GROUPS.items() if g == model_name), "C")
        if self._autofill is None:
            raise RuntimeError("Hermes router has no keys configured (see .env.example)")
        candidates = to_odysseus_candidates(tier, self._autofill.nvidia_keys,
                                            self._autofill.openrouter_key)
        if not candidates:
            raise RuntimeError(f"No endpoint available for {model_name}")
        return await llm_call_async_with_fallback(
            candidates, messages=messages, temperature=temperature,
            max_tokens=max_tokens, workload="background")

    async def complete_with_fallback(self, group: str, messages: List[Dict],
                                     **kwargs) -> str:
        """Try the group's fallback chain in order; last error wins."""
        last_exc: Optional[Exception] = None
        # LiteLLM Router already walks fallbacks; degraded path walks tiers.
        try:
            return await self.complete(group, messages, **kwargs)
        except DailyCapExceeded as exc:
            last_exc = exc
        except Exception as exc:
            last_exc = exc
        if self.degraded and self._autofill is not None:
            # Degraded: try next tier down (A -> B -> C) via llm_core order.
            order = ["A", "B", "C"]
            current = next((t for t, g in TIER_GROUPS.items() if g == group), "C")
            for nxt in order[order.index(current) + 1:]:
                try:
                    return await self._complete_via_llm_core(
                        TIER_GROUPS[nxt], messages,
                        temperature=kwargs.get("temperature", 0.7),
                        max_tokens=kwargs.get("max_tokens", 2000),
                        owner=kwargs.get("owner"))
                except Exception as exc:
                    last_exc = exc
        assert last_exc is not None
        raise last_exc

    # -- introspection ----------------------------------------------------
    def describe(self) -> Dict[str, Any]:
        base = self._autofill.describe() if self._autofill else {"ready": False}
        return {
            **base,
            "litellm": litellm_status(),
            "degraded": self.degraded,
            "router_error": self._router_error,
            "live_missing": self._live_missing,
            "scrub_enabled": scrub_enabled(),
            "hard_limits": {"pre_call_checks": list(PRECALL_CHECKS),
                            "num_retries": 0,
                            "openrouter_rpd": (self._autofill.openrouter_daily_cap
                                              if self._autofill else None)},
        }


def _response_text(resp: Any) -> str:
    """Extract text from a litellm completion response (defensive)."""
    try:
        choices = getattr(resp, "choices", None) or []
        if choices:
            msg = getattr(choices[0], "message", None)
            content = getattr(msg, "content", None) if msg is not None else None
            if isinstance(content, str):
                return content
    except Exception:
        pass
    try:
        return str(resp["choices"][0]["message"]["content"])
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Optional local gateway (OpenAI-compatible, paced doorway for other tools)
# ---------------------------------------------------------------------------

def _env_ref_for_key(api_key: str, af) -> str:
    """Map a deployment's plaintext key back to its ``os.environ/NAME`` ref.

    Gateway mode must never write provider keys into the rendered YAML
    (that file lives on disk for the proxy's lifetime, and previously was
    never deleted). Keys that did not come from the environment cannot be
    represented safely, so this fails closed instead of leaking them.
    """
    if af is not None and af.openrouter_key and api_key == af.openrouter_key:
        return "os.environ/OPENROUTER_API_KEY"
    for i, key in enumerate(getattr(af, "nvidia_keys", []) or []):
        if api_key == key:
            name = "NVIDIA_API_KEY" if i == 0 else f"NVIDIA_API_KEY_{i + 1}"
            return f"os.environ/{name}"
    raise ValueError(
        "gateway_config: a deployment key is not present in the "
        "environment (NVIDIA_API_KEY[_N] / OPENROUTER_API_KEY); refusing "
        "to write plaintext key material into gateway config")


def gateway_config(autofill=None) -> Dict[str, Any]:
    """LiteLLM proxy config dict for ``litellm --config`` gateway mode.

    Every ``api_key`` is rendered as an ``os.environ/…`` reference (the
    child proxy process inherits this process's environment), so the
    config dict — and any file rendered from it — contains no secrets.
    """
    af = autofill or autofill_from_env()
    deployments = copy.deepcopy(af.deployments)
    for dep in deployments:
        params = dep.get("litellm_params") or {}
        if params.get("api_key"):
            params["api_key"] = _env_ref_for_key(params["api_key"], af)
    return {"model_list": deployments, "fallbacks": af.fallbacks,
            "general_settings": {"master_key": "os.environ/LITELLM_MASTER_KEY"}}


async def serve_gateway(host: str = "127.0.0.1", port: int = 4000) -> None:
    """Serve the paced gateway (blocking; run in a thread/process).

    Binds loopback by default. Refuses to start without a real
    ``LITELLM_MASTER_KEY`` in the environment (the proxy would otherwise
    have no admin auth), and always deletes the rendered temp config —
    which contains only ``os.environ/…`` references — on exit.
    """
    import subprocess
    import sys
    import tempfile
    import yaml  # type: ignore
    master_key = (os.environ.get("LITELLM_MASTER_KEY") or "").strip()
    if not master_key or "CHANGE_ME" in master_key:
        raise RuntimeError(
            "serve_gateway: set a strong LITELLM_MASTER_KEY in the "
            "environment first (e.g. sk-$(openssl rand -hex 32)); "
            "refusing to start an unauthenticated gateway")
    cfg = gateway_config()
    path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
                "w", suffix=".yaml", delete=False) as fh:
            yaml.safe_dump(cfg, fh)
            path = Path(fh.name)
        subprocess.run([sys.executable, "-m", "litellm", "--config", str(path),
                        "--host", host, "--port", str(port)], check=True)
    finally:
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.warning("serve_gateway: could not delete temp config %s", path)
