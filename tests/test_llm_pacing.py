"""App-path pacing (Track E2): which hosts are paced, and does it actually wait."""
from __future__ import annotations

import asyncio
import time

import pytest

from src import llm_pacing
from src.hermes_pacer import DailyCapExceeded

OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
NVIDIA = "https://integrate.api.nvidia.com/v1/chat/completions"
GROQ = "https://api.groq.com/openai/v1/chat/completions"
LOCAL = "http://localhost:11434/v1/chat/completions"
OPENAI = "https://api.openai.com/v1/chat/completions"


def test_only_published_limit_hosts_are_paced():
    assert llm_pacing.is_paced_url(OPENROUTER)
    assert llm_pacing.is_paced_url(NVIDIA)
    assert llm_pacing.is_paced_url(GROQ)
    # Never add latency to local, paid or unknown endpoints.
    assert not llm_pacing.is_paced_url(LOCAL)
    assert not llm_pacing.is_paced_url(OPENAI)
    assert not llm_pacing.is_paced_url("")
    # A lookalike host must not match.
    assert not llm_pacing.is_paced_url("https://openrouter.ai.evil.test/v1")


def test_pacer_config_matches_the_published_limits():
    or_cfg = llm_pacing.pacer_config_for(OPENROUTER)
    assert or_cfg is not None
    assert (or_cfg.rpm, or_cfg.min_interval, or_cfg.max_parallel) == (18, 3.40, 1)
    assert or_cfg.daily_cap == 50

    nv_cfg = llm_pacing.pacer_config_for(NVIDIA)
    assert nv_cfg is not None
    assert (nv_cfg.rpm, nv_cfg.min_interval, nv_cfg.max_parallel) == (38, 1.60, 1)
    assert nv_cfg.daily_cap is None

    groq_cfg = llm_pacing.pacer_config_for(GROQ)
    assert groq_cfg is not None
    assert (groq_cfg.rpm, groq_cfg.daily_cap) == (30, 1000)


def test_daily_cap_is_configurable(monkeypatch):
    monkeypatch.setenv("ODYSSEUS_OPENROUTER_DAILY_CAP", "1000")
    assert llm_pacing.pacer_config_for(OPENROUTER).daily_cap == 1000
    monkeypatch.setenv("ODYSSEUS_OPENROUTER_DAILY_CAP", "nonsense")
    assert llm_pacing.pacer_config_for(OPENROUTER).daily_cap == 50


def test_toggle_disables_pacing(monkeypatch):
    monkeypatch.setenv("ODYSSEUS_LLM_PACING", "0")
    assert not llm_pacing.pacing_enabled()
    assert llm_pacing.pacer_for(OPENROUTER, {"Authorization": "Bearer sk-or-v1-x"}) is None
    monkeypatch.setenv("ODYSSEUS_LLM_PACING", "1")
    assert llm_pacing.pacing_enabled()


def test_keyless_or_unkeyed_requests_are_not_paced():
    assert llm_pacing.pacer_for(OPENROUTER, None) is None
    assert llm_pacing.pacer_for(OPENROUTER, {}) is None
    # A keyed host with a credential does get a pacer.
    pacer = llm_pacing.pacer_for(OPENROUTER, {"Authorization": "Bearer sk-or-v1-pacing-test"})
    assert pacer is not None


def test_pacing_waits_between_two_dispatches():
    headers = {"Authorization": "Bearer nvapi-pacing-wait-key"}
    url = NVIDIA

    async def two_calls():
        await llm_pacing.pace_async(url, headers)
        started = time.monotonic()
        waited = await llm_pacing.pace_async(url, headers)
        return waited, time.monotonic() - started

    waited, elapsed = asyncio.run(two_calls())
    assert waited >= 1.55 and elapsed >= 1.55


def test_different_keys_do_not_block_each_other():
    async def two_keys():
        await llm_pacing.pace_async(NVIDIA, {"Authorization": "Bearer nvapi-key-a"})
        started = time.monotonic()
        await llm_pacing.pace_async(NVIDIA, {"Authorization": "Bearer nvapi-key-b"})
        return time.monotonic() - started

    assert asyncio.run(two_keys()) < 0.5


def test_exhausted_daily_budget_raises_before_dispatch(monkeypatch):
    monkeypatch.setenv("ODYSSEUS_OPENROUTER_DAILY_CAP", "1")
    headers = {"Authorization": "Bearer sk-or-v1-budget-test"}

    async def spend():
        await llm_pacing.pace_async(OPENROUTER, headers, model="x:free")
        await llm_pacing.pace_async(OPENROUTER, headers, model="x:free")

    with pytest.raises(DailyCapExceeded):
        asyncio.run(spend())


def test_describe_reports_state_without_leaking_the_key():
    described = llm_pacing.describe(OPENROUTER, {"Authorization": "Bearer sk-or-v1-secret-xyz"})
    assert described["paced"] is True
    assert described["rpm"] == 18
    assert "sk-or-v1-secret-xyz" not in str(described)
    assert llm_pacing.describe(LOCAL, {"Authorization": "Bearer x"})["paced"] is False


def test_model_selector_is_off_by_default(monkeypatch):
    monkeypatch.delenv("ODYSSEUS_OPENROUTER_MODEL_SELECTOR", raising=False)
    assert llm_pacing.effective_model(OPENROUTER, "anthropic/claude-x", "background") == "anthropic/claude-x"


def test_model_selector_rewrites_background_openrouter_only(monkeypatch):
    monkeypatch.setenv("ODYSSEUS_OPENROUTER_MODEL_SELECTOR", "1")
    assert llm_pacing.effective_model(OPENROUTER, "anthropic/claude-x", "background") == "anthropic/claude-x:free"
    # Already free, foreground, or another host are untouched.
    assert llm_pacing.effective_model(OPENROUTER, "x:free", "background") == "x:free"
    assert llm_pacing.effective_model(OPENROUTER, "anthropic/claude-x", "foreground") == "anthropic/claude-x"
    assert llm_pacing.effective_model(NVIDIA, "moonshotai/kimi", "background") == "moonshotai/kimi"


# --------------------------------------------------------------------------- E3: fanout spacing
def test_concurrent_fanout_on_one_key_serialises_by_min_interval():
    """Four council members on one key are spaced, not fired together.

    The council fans out concurrently (`asyncio.gather`-style). The pacer's
    min-interval is what turns that burst into a spaced walk on one key — a
    second member must wait behind the first.
    """
    headers = {"Authorization": "Bearer nvapi-fanout-same-key"}
    started = time.monotonic()

    async def fanout():
        waits = await asyncio.gather(*[
            llm_pacing.pace_async(NVIDIA, headers, model="m") for _ in range(4)
        ])
        return waits

    waits = asyncio.run(fanout())
    elapsed = time.monotonic() - started
    # First dispatch is immediate; the next three wait ~1.6s, ~3.2s, ~4.8s.
    assert waits[0] == 0.0
    assert all(w >= 1.5 for w in waits[1:])
    assert elapsed >= 4.5 and elapsed < 8.0


def test_fanout_over_distinct_keys_does_not_wait():
    """A 4-member council spread over 4 keys runs in parallel."""
    headers = [{"Authorization": f"Bearer nvapi-fanout-key-{i}"} for i in range(4)]
    started = time.monotonic()

    async def fanout():
        return await asyncio.gather(*[
            llm_pacing.pace_async(NVIDIA, h, model="m") for h in headers
        ])

    waits = asyncio.run(fanout())
    assert all(w == 0.0 for w in waits)
    assert time.monotonic() - started < 0.5
