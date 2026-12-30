"""Hermes Lite pacer — monotonic per-key dispatch limiter (no 429 storms).

Hard invariants from the harness spec (non-negotiable):

* NVIDIA NIM (``build.nvidia.com``): ~40 RPM per API key.
  Enforced as ``rpm=38``, ``max_parallel_requests=1`` and a monotonic
  pre-request pacer of ``>= 1.60s`` between dispatches *per key*.
  ``NVIDIA_API_KEY`` + optional ``NVIDIA_API_KEY_2..N`` round-robin pool.
* OpenRouter ``:free``: 20 RPM; 50 req/UTC day (< $10 credits) or
  1,000 req/UTC day (>= $10). Failed/429 calls count against the daily cap.
  Enforced as ``rpm=18``, ``max_parallel_requests=1``, pacer ``>= 3.40s``
  and ``num_retries=0`` on ``:free`` deployments (see ``hermes_router``).

Design:

* One :class:`KeyPacer` per API key (fingerprint, never the raw key).
* Thread-safe (``threading.Lock``) and async-safe (``asyncio.Lock`` +
  ``asyncio.sleep``). The sync ``acquire()`` blocks; ``acquire_async()``
  never blocks the event loop.
* Monotonic clock only (``time.monotonic``) — wall-clock jumps cannot
  open a burst window.
* Token-bucket *and* min-interval: both must pass. The bucket caps the
  sliding 60s window at ``rpm``; the min-interval caps burst spacing.
* ``max_parallel_requests=1`` is enforced with a semaphore so a council
  fan-out or a tool loop can never put two requests on the same key at
  once. Different keys pace independently (round-robin pool).
* Daily-cap accounting for OpenRouter ``:free`` (UTC day bucket). When the
  cap is hit the pacer refuses *before* dispatch so a 429 never burns
  quota — the caller fails over to the next tier instead.
* No network I/O, no logging of keys. ``describe()`` is browser-safe.

Windows 11 / Python 3.11+ friendly: stdlib only, no local weights.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Hard limits (spec §2). Kept as constants so tests can pin them.
# ---------------------------------------------------------------------------

NVIDIA_RPM = 38
NVIDIA_MIN_INTERVAL = 1.60
NVIDIA_MAX_PARALLEL = 1

OPENROUTER_FREE_RPM = 18
OPENROUTER_FREE_MIN_INTERVAL = 3.40
OPENROUTER_FREE_MAX_PARALLEL = 1
OPENROUTER_FREE_DAILY_CAP_LOW = 50        # < $10 credits
OPENROUTER_FREE_DAILY_CAP_HIGH = 1000     # >= $10 credits

# LiteLLM security pin (spec §1): never resolve to 1.82.7 / 1.82.8.
# The mandated floor 1.82.9 is the *minimum*; it still admits 20 published
# advisories (4 critical, incl. SSTI in /prompts/test and MCP auth bypass).
# LITELLM_MIN_SAFE_VERSION is aligned with the floor actually pinned in
# requirements.txt (>=1.114.2), not merely the oldest clean release: the
# earlier 1.100.4 floor still admitted GHSA-237m-2qxv-ww7c (semantic-cache
# cross-tenant responses, fixed in 1.101.0), which the advisory audit had
# missed, and 1.101.x-1.103.x sit inside GHSA-7hp6-4w63-5g45 backport
# windows. A single floor at the tested pin removes that whole class.
# tests/test_litellm_pin_advisories.py fails if this drifts.
LITELLM_MIN_VERSION = "1.82.9"
LITELLM_MIN_SAFE_VERSION = "1.114.2"
LITELLM_COMPROMISED = ("1.82.7", "1.82.8")


def key_fingerprint(api_key: Optional[str]) -> str:
    """Stable non-secret id for a key (first 16 hex of SHA-256)."""
    raw = (api_key or "").strip()
    if not raw:
        return ""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def mask_key(api_key: Optional[str]) -> str:
    """``nvapi-…1a2b`` — enough to tell keys apart, never enough to use one."""
    key = (api_key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return key[0] + "…" if len(key) > 1 else "…"
    return f"{key[:6]}…{key[-4:]}"


@dataclass
class PacerConfig:
    """Per-key pacing knobs. Defaults are the spec's hard limits."""

    rpm: int = NVIDIA_RPM
    min_interval: float = NVIDIA_MIN_INTERVAL
    max_parallel: int = NVIDIA_MAX_PARALLEL
    daily_cap: Optional[int] = None  # None = no daily cap (NVIDIA trial)

    def __post_init__(self):
        if self.rpm <= 0:
            raise ValueError("rpm must be > 0")
        if self.min_interval < 0:
            raise ValueError("min_interval must be >= 0")
        if self.max_parallel < 1:
            raise ValueError("max_parallel must be >= 1")
        if self.daily_cap is not None and self.daily_cap <= 0:
            raise ValueError("daily_cap must be > 0 or None")


def nvidia_config() -> PacerConfig:
    return PacerConfig(rpm=NVIDIA_RPM, min_interval=NVIDIA_MIN_INTERVAL,
                       max_parallel=NVIDIA_MAX_PARALLEL, daily_cap=None)


def openrouter_free_config(daily_cap: int = OPENROUTER_FREE_DAILY_CAP_LOW) -> PacerConfig:
    return PacerConfig(rpm=OPENROUTER_FREE_RPM, min_interval=OPENROUTER_FREE_MIN_INTERVAL,
                       max_parallel=OPENROUTER_FREE_MAX_PARALLEL, daily_cap=daily_cap)


class DailyCapExceeded(RuntimeError):
    """Raised *before* dispatch when the :free daily cap is spent.

    Callers must fail over to the next tier instead of retrying — a retry
    would burn quota and still 429.
    """


class KeyPacer:
    """Monotonic min-interval + sliding-window limiter for one API key.

    Usage (sync)::

        pacer = KeyPacer("nvapi-…", nvidia_config())
        with pacer.slot():          # blocks until dispatch is allowed
            ...call the API...

    Usage (async)::

        async with pacer.slot_async():
            ...await the API...

    ``acquire()`` / ``acquire_async()`` reserve a dispatch instant without
    holding the parallel slot (for callers that manage their own semaphore).
    """

    def __init__(self, api_key: str, config: Optional[PacerConfig] = None,
                 *, label: str = ""):
        self._fp = key_fingerprint(api_key)
        self._label = label or mask_key(api_key)
        self.config = config or nvidia_config()
        self._lock = threading.Lock()
        self._async_lock: Optional[asyncio.Lock] = None
        self._sem = threading.Semaphore(self.config.max_parallel)
        self._async_sem: Optional[asyncio.Semaphore] = None
        self._last_dispatch: float = 0.0
        self._dispatch_log: List[float] = []
        self._day_bucket: str = ""
        self._day_count: int = 0
        self._total: int = 0
        self._waited: float = 0.0

    # -- identity ---------------------------------------------------------
    @property
    def fingerprint(self) -> str:
        return self._fp

    @property
    def label(self) -> str:
        return self._label

    # -- internals --------------------------------------------------------
    def _utc_day(self) -> str:
        # UTC day bucket for the :free daily cap. time.gmtime is monotonic-
        # enough for a day boundary; the *spacing* below stays monotonic.
        return time.strftime("%Y-%m-%d", time.gmtime())

    def _check_daily_cap_locked(self) -> None:
        if self.config.daily_cap is None:
            return
        day = self._utc_day()
        if day != self._day_bucket:
            self._day_bucket = day
            self._day_count = 0
        if self._day_count >= self.config.daily_cap:
            raise DailyCapExceeded(
                f"daily cap reached for {self._label} "
                f"({self._day_count}/{self.config.daily_cap} on {day} UTC); "
                "fail over to the next tier instead of retrying"
            )

    def _reserve_locked(self, now: float) -> float:
        """Return the earliest allowed dispatch instant; record it.

        Caller must hold ``self._lock``. Advances ``_last_dispatch`` and
        appends to the sliding window so concurrent reservers queue up.
        """
        self._check_daily_cap_locked()
        earliest = self._last_dispatch + self.config.min_interval
        # Sliding 60s window: at most rpm dispatches in any 60s.
        cutoff = now - 60.0
        self._dispatch_log = [t for t in self._dispatch_log if t > cutoff]
        if len(self._dispatch_log) >= self.config.rpm:
            window_earliest = self._dispatch_log[0] + 60.0
            earliest = max(earliest, window_earliest)
        dispatch_at = max(now, earliest)
        self._last_dispatch = dispatch_at
        self._dispatch_log.append(dispatch_at)
        self._day_count += 1
        self._total += 1
        return dispatch_at

    def _wait_seconds(self, dispatch_at: float, now: float) -> float:
        wait = max(0.0, dispatch_at - now)
        if wait > 0:
            self._waited += wait
        return wait

    # -- sync API ---------------------------------------------------------
    def acquire(self) -> float:
        """Block until this key may dispatch. Returns seconds waited."""
        with self._lock:
            now = time.monotonic()
            dispatch_at = self._reserve_locked(now)
            wait = self._wait_seconds(dispatch_at, now)
        if wait > 0:
            time.sleep(wait)
        return wait

    def try_acquire(self) -> Tuple[bool, float]:
        """Non-blocking probe: (allowed, wait_seconds). Never reserves."""
        with self._lock:
            self._check_daily_cap_locked()
            now = time.monotonic()
            earliest = self._last_dispatch + self.config.min_interval
            cutoff = now - 60.0
            log = [t for t in self._dispatch_log if t > cutoff]
            if len(log) >= self.config.rpm:
                earliest = max(earliest, log[0] + 60.0)
            wait = max(0.0, earliest - now)
            return (wait <= 0.0, wait)

    # -- async API --------------------------------------------------------
    def _ensure_async_primitives(self) -> None:
        if self._async_lock is None:
            self._async_lock = asyncio.Lock()
        if self._async_sem is None:
            self._async_sem = asyncio.Semaphore(self.config.max_parallel)

    async def acquire_async(self) -> float:
        """Async ``acquire()`` — never blocks the event loop."""
        self._ensure_async_primitives()
        assert self._async_lock is not None
        async with self._async_lock:
            now = time.monotonic()
            dispatch_at = self._reserve_locked(now)
            wait = self._wait_seconds(dispatch_at, now)
        if wait > 0:
            await asyncio.sleep(wait)
        return wait

    # -- slot context managers (parallel cap + pacing) --------------------
    def slot(self):
        """Sync context manager: pace, then hold one parallel slot."""
        pacer = self

        class _Slot:
            def __enter__(self):
                pacer.acquire()
                pacer._sem.acquire()
                return pacer

            def __exit__(self, *exc):
                pacer._sem.release()
                return False

        return _Slot()

    def slot_async(self):
        """Async context manager: pace, then hold one parallel slot."""
        pacer = self

        class _AsyncSlot:
            async def __aenter__(self):
                await pacer.acquire_async()
                pacer._ensure_async_primitives()
                assert pacer._async_sem is not None
                await pacer._async_sem.acquire()
                return pacer

            async def __aexit__(self, *exc):
                assert pacer._async_sem is not None
                pacer._async_sem.release()
                return False

        return _AsyncSlot()

    # -- introspection ----------------------------------------------------
    def describe(self) -> Dict:
        with self._lock:
            now = time.monotonic()
            cutoff = now - 60.0
            in_window = len([t for t in self._dispatch_log if t > cutoff])
            return {
                "label": self._label,
                "fingerprint": self._fp,
                "rpm": self.config.rpm,
                "min_interval": self.config.min_interval,
                "max_parallel": self.config.max_parallel,
                "daily_cap": self.config.daily_cap,
                "day": self._day_bucket or self._utc_day(),
                "day_used": self._day_count,
                "in_window_60s": in_window,
                "total_dispatches": self._total,
                "total_waited_seconds": round(self._waited, 2),
            }

    def reset(self) -> None:
        with self._lock:
            self._last_dispatch = 0.0
            self._dispatch_log = []
            self._day_bucket = ""
            self._day_count = 0
            self._total = 0
            self._waited = 0.0


# ---------------------------------------------------------------------------
# Pool: one pacer per key, round-robin selection.
# ---------------------------------------------------------------------------

class PacerPool:
    """Round-robin pool of :class:`KeyPacer` (NVIDIA_API_KEY + _2..N).

    Selection is deterministic round-robin over *healthy* pacers (daily cap
    not spent). A pacer whose daily cap is spent is skipped so the caller
    fails over to the next tier instead of burning a 429.
    """

    def __init__(self, pacers: List[KeyPacer]):
        if not pacers:
            raise ValueError("PacerPool needs at least one pacer")
        self._pacers = list(pacers)
        self._lock = threading.Lock()
        self._next = 0

    @property
    def pacers(self) -> List[KeyPacer]:
        return list(self._pacers)

    def __len__(self) -> int:
        return len(self._pacers)

    def next_pacer(self) -> KeyPacer:
        """Next pacer in round-robin order (skips daily-capped pacers)."""
        with self._lock:
            n = len(self._pacers)
            for _ in range(n):
                candidate = self._pacers[self._next % n]
                self._next += 1
                try:
                    with candidate._lock:
                        candidate._check_daily_cap_locked()
                    return candidate
                except DailyCapExceeded:
                    continue
            # All capped: return the first so the caller raises the cap
            # error from acquire() with full context.
            return self._pacers[0]

    def describe(self) -> Dict:
        return {"key_count": len(self._pacers),
                "keys": [p.describe() for p in self._pacers]}


# Global registry so the router and harness share pacers per key fingerprint.
_REGISTRY: Dict[str, KeyPacer] = {}
_REGISTRY_LOCK = threading.Lock()


def get_pacer(api_key: str, config: Optional[PacerConfig] = None,
              *, label: str = "") -> KeyPacer:
    """Return the shared pacer for a key (created on first use)."""
    fp = key_fingerprint(api_key)
    if not fp:
        raise ValueError("api_key is required")
    with _REGISTRY_LOCK:
        pacer = _REGISTRY.get(fp)
        if pacer is None:
            pacer = KeyPacer(api_key, config, label=label)
            _REGISTRY[fp] = pacer
        return pacer


def reset_registry() -> None:
    with _REGISTRY_LOCK:
        _REGISTRY.clear()


def describe_registry() -> Dict:
    with _REGISTRY_LOCK:
        return {fp: p.describe() for fp, p in _REGISTRY.items()}


def litellm_version_ok(version: Optional[str]) -> bool:
    """True when ``version`` satisfies the hardened security pin.

    Requires ``>= LITELLM_MIN_SAFE_VERSION`` (1.114.2, the pinned/tested
    floor) — the mandated 1.82.9 floor admits 20 published advisories and
    1.100.4 still admitted GHSA-237m-2qxv-ww7c — and never the compromised
    ``1.82.7`` / ``1.82.8`` builds.

    ``None`` (litellm not installed) is *not* ok — callers fall back to the
    Odysseus ``llm_core`` path instead of importing litellm.
    """
    if not version:
        return False
    if version in LITELLM_COMPROMISED:
        return False
    try:
        parts = [int(x) for x in str(version).split(".")[:3]]
    except ValueError:
        return False
    while len(parts) < 3:
        parts.append(0)
    floor = [int(x) for x in LITELLM_MIN_SAFE_VERSION.split(".")]
    return parts >= floor
