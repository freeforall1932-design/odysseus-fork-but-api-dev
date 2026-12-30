"""Hermes pacer: monotonic min-interval, rpm window, daily cap, pool."""
import time

import pytest

from src.hermes_pacer import (
    NVIDIA_MIN_INTERVAL,
    NVIDIA_RPM,
    OPENROUTER_FREE_MIN_INTERVAL,
    OPENROUTER_FREE_RPM,
    DailyCapExceeded,
    KeyPacer,
    PacerConfig,
    PacerPool,
    get_pacer,
    litellm_version_ok,
    nvidia_config,
    openrouter_free_config,
    reset_registry,
)


def test_hard_limits_are_pinned():
    assert (NVIDIA_RPM, NVIDIA_MIN_INTERVAL) == (38, 1.60)
    assert (OPENROUTER_FREE_RPM, OPENROUTER_FREE_MIN_INTERVAL) == (18, 3.40)
    assert nvidia_config().max_parallel == 1
    assert openrouter_free_config().max_parallel == 1


def test_min_interval_spaces_dispatches():
    pacer = KeyPacer("nvapi-test-0001", PacerConfig(rpm=100, min_interval=0.20, max_parallel=1))
    start = time.monotonic()
    pacer.acquire()
    pacer.acquire()
    elapsed = time.monotonic() - start
    assert elapsed >= 0.18


def test_rpm_window_caps_60s():
    pacer = KeyPacer("nvapi-test-0002", PacerConfig(rpm=2, min_interval=0.0, max_parallel=1))
    pacer.acquire()
    pacer.acquire()
    allowed, wait = pacer.try_acquire()
    assert not allowed and wait > 0


def test_daily_cap_refuses_before_dispatch():
    pacer = KeyPacer("sk-or-v1-test", PacerConfig(rpm=100, min_interval=0.0, max_parallel=1, daily_cap=2))
    pacer.acquire()
    pacer.acquire()
    with pytest.raises(DailyCapExceeded):
        pacer.acquire()


def test_pool_round_robin_and_cap_skip():
    pool = PacerPool([KeyPacer("nvapi-a", nvidia_config()), KeyPacer("nvapi-b", nvidia_config())])
    assert pool.next_pacer().fingerprint != pool.next_pacer().fingerprint
    assert pool.next_pacer().fingerprint == pool.pacers[0].fingerprint


def test_registry_shares_pacer_per_key():
    reset_registry()
    try:
        a = get_pacer("nvapi-shared-key", nvidia_config())
        b = get_pacer("nvapi-shared-key", nvidia_config())
        assert a is b
    finally:
        reset_registry()


def test_litellm_pin_rejects_compromised():
    # Floor is the pinned/tested 1.114.2: 1.100.4 still admitted
    # GHSA-237m-2qxv-ww7c (fixed 1.101.0) and 1.101-1.103.x are inside
    # GHSA-7hp6-4w63-5g45 backport windows — see test_litellm_pin_advisories.
    assert not litellm_version_ok("1.100.4")
    assert not litellm_version_ok("1.103.0")
    assert litellm_version_ok("1.114.2")
    assert not litellm_version_ok("1.82.7")
    assert not litellm_version_ok("1.82.8")
    assert not litellm_version_ok(None)
    assert not litellm_version_ok("")


def test_describe_never_leaks_key():
    pacer = KeyPacer("nvapi-super-secret-key-1234", nvidia_config())
    described = str(pacer.describe())
    assert "super-secret" not in described
    assert pacer.describe()["fingerprint"] != "nvapi-super-secret-key-1234"


async def test_async_acquire_spaces():
    pacer = KeyPacer("nvapi-test-0003", PacerConfig(rpm=100, min_interval=0.05, max_parallel=1))
    start = time.monotonic()
    await pacer.acquire_async()
    await pacer.acquire_async()
    assert time.monotonic() - start >= 0.04
