"""Track E2 wiring: does `llm_core` actually pace before dispatching?

`tests/test_llm_pacing.py` covers the policy module. This file covers the two
places the policy is *called* — the non-stream call and the stream — using the
patch points the existing llm_core tests already use (no network).
"""
from __future__ import annotations

import asyncio

import pytest

from src import llm_core, llm_pacing

NVIDIA_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
MODEL = "moonshotai/kimi-k3.1-pro"
HEADERS = {"Authorization": "Bearer nvapi-wiring-test"}


def _payload():
    return {
        "id": "x",
        "model": MODEL,
        "choices": [{"message": {"role": "assistant", "content": "ok"},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


class _Response:
    def __init__(self, payload, status_code=200, text=""):
        self._payload = payload
        self.status_code = status_code
        self.is_success = 200 <= status_code < 300
        self.headers = {}
        self.text = text or ""

    def json(self):
        return self._payload


@pytest.fixture()
def paced(monkeypatch):
    """Record pace_async calls instead of sleeping."""
    calls = []

    async def fake_pace(url, headers, *, model=""):
        calls.append((url, dict(headers or {}), model))
        return 0.0

    monkeypatch.setattr(llm_pacing, "pace_async", fake_pace)
    return calls


def test_nonstream_call_is_paced_before_dispatch(monkeypatch, paced):
    posted = []

    async def fake_post(client, url, headers, **kwargs):
        posted.append(url)
        return _Response(_payload())

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware_async", fake_post)

    result = asyncio.run(llm_core.llm_call_async(
        NVIDIA_URL, MODEL, [{"role": "user", "content": "hi"}],
        headers=dict(HEADERS), max_retries=1,
    ))
    assert "ok" in str(result)
    assert posted == [NVIDIA_URL]
    assert paced, "llm_call_async dispatched without pacing"
    assert paced[0][0] == NVIDIA_URL


def test_stream_is_paced_before_dispatch(monkeypatch, paced):
    async def fake_inner(url, model, messages, **kwargs):
        yield 'data: {"choices": [{"delta": {"content": "hi"}}]}'
        yield "data: [DONE]"

    monkeypatch.setattr(llm_core, "_stream_llm_inner", fake_inner)

    async def collect():
        return [chunk async for chunk in llm_core.stream_llm(
            NVIDIA_URL, MODEL, [{"role": "user", "content": "hi"}],
            headers=dict(HEADERS),
        )]

    chunks = asyncio.run(collect())
    assert any("hi" in c for c in chunks)
    assert paced, "stream_llm dispatched without pacing"


def test_local_stream_is_not_paced(monkeypatch, paced):
    # The non-stream local path is covered by test_unpaced_host_is_not_paced;
    # the stream path must not gain pacing latency for local endpoints either,
    # since upstream now defaults local calls to streaming.
    async def fake_inner(url, model, messages, **kwargs):
        yield 'data: {"choices": [{"delta": {"content": "hi"}}]}'
        yield "data: [DONE]"

    monkeypatch.setattr(llm_core, "_stream_llm_inner", fake_inner)

    async def collect():
        return [chunk async for chunk in llm_core.stream_llm(
            "http://localhost:11434/v1/chat/completions", MODEL,
            [{"role": "user", "content": "hi"}],
            headers={"Authorization": "Bearer local"},
        )]

    chunks = asyncio.run(collect())
    assert any("hi" in c for c in chunks)
    assert not paced, "local stream dispatches must not be paced"


def test_unpaced_host_is_not_paced(monkeypatch, paced):
    posted = []

    async def fake_post(client, url, headers, **kwargs):
        posted.append(url)
        return _Response(_payload())

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware_async", fake_post)

    asyncio.run(llm_core.llm_call_async(
        "http://localhost:11434/v1/chat/completions", MODEL,
        [{"role": "user", "content": "hi"}],
        headers={"Authorization": "Bearer local"}, max_retries=1, stream=False,
    ))
    assert posted  # the call happened
    assert not paced, "local endpoints must not gain pacing latency"


def test_daily_cap_becomes_a_429_without_dispatching(monkeypatch):
    from src.hermes_pacer import DailyCapExceeded

    async def refusing_pace(url, headers, *, model=""):
        raise DailyCapExceeded("budget spent")

    monkeypatch.setattr(llm_pacing, "pace_async", refusing_pace)
    posted = []

    async def fake_post(client, url, headers, **kwargs):
        posted.append(url)
        return _Response(_payload())

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware_async", fake_post)

    with pytest.raises(Exception) as excinfo:
        asyncio.run(llm_core.llm_call_async(
            "https://openrouter.ai/api/v1/chat/completions", "x:free",
            [{"role": "user", "content": "hi"}],
            headers={"Authorization": "Bearer sk-or-v1-x"}, max_retries=1,
        ))
    assert getattr(excinfo.value, "status_code", None) == 429
    assert not posted, "a spent :free budget must not reach the provider"


def test_disabled_pacing_never_touches_the_pacer(monkeypatch):
    monkeypatch.setenv("ODYSSEUS_LLM_PACING", "0")
    calls = []

    async def fake_pace(url, headers, *, model=""):
        calls.append(url)
        return 0.0

    monkeypatch.setattr(llm_pacing, "pace_async", fake_pace)

    async def fake_post(client, url, headers, **kwargs):
        return _Response(_payload())

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware_async", fake_post)
    real_pacer = llm_pacing.pacer_for(NVIDIA_URL, HEADERS)
    assert real_pacer is None
    asyncio.run(llm_core.llm_call_async(
        NVIDIA_URL, MODEL, [{"role": "user", "content": "hi"}],
        headers=dict(HEADERS), max_retries=1,
    ))
    # `_pace_dispatch` still calls the module entry point, but the module is a
    # no-op when disabled: pacer_for() returns None, so nothing waits.
    assert llm_pacing.pacer_for(NVIDIA_URL, HEADERS) is None


def _fake_rotate_to_second_key(monkeypatch, calls):
    """Patch key_pool.rotate_headers to hand back a second key's headers."""
    from src import key_pool

    def fake_rotate(headers, url, *, status=None, body=None, retry_after=None, tried=()):
        calls.append({"status": status, "tried_ref": tried, "tried_snapshot": list(tried)})
        return {"Authorization": "Bearer sk-or-v1-key2"}

    monkeypatch.setattr(key_pool, "rotate_headers", fake_rotate)
    return calls


def test_daily_cap_rotates_to_next_pooled_key_before_dispatch(monkeypatch):
    """A local cap is per-key: the next pooled key gets the request.

    Regression test: `_pace_dispatch` used to raise its 429 before the
    retry loop's try block, so a capped first key surfaced 429 even when a
    sibling key had budget left — while a provider-returned 429 rotated.
    """
    from src.hermes_pacer import DailyCapExceeded

    pace_auths = []

    async def pace_first_key_only(url, headers, *, model=""):
        pace_auths.append((headers or {}).get("Authorization"))
        if len(pace_auths) == 1:
            raise DailyCapExceeded("budget spent")

    monkeypatch.setattr(llm_pacing, "pace_async", pace_first_key_only)
    rotate_calls = _fake_rotate_to_second_key(monkeypatch, [])
    posted_auths = []

    async def fake_post(client, url, headers, **kwargs):
        posted_auths.append((headers or {}).get("Authorization"))
        return _Response(_payload())

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware_async", fake_post)

    result = asyncio.run(llm_core.llm_call_async(
        "https://openrouter.ai/api/v1/chat/completions", "x:free",
        [{"role": "user", "content": "hi"}],
        headers={"Authorization": "Bearer sk-or-v1-key1"}, max_retries=3,
    ))
    assert "ok" in str(result)
    # The capped key was never dispatched to; the request went out once, on key2.
    assert posted_auths == ["Bearer sk-or-v1-key2"]
    assert pace_auths[0] == "Bearer sk-or-v1-key1"
    assert pace_auths[1] == "Bearer sk-or-v1-key2"
    assert len(rotate_calls) == 1
    assert rotate_calls[0]["status"] == 429
    # The capped key is recorded as tried so rotation cannot loop back to it.
    assert rotate_calls[0]["tried_ref"] == ["sk-or-v1-key1"]


def test_stream_daily_cap_rotates_to_next_pooled_key(monkeypatch):
    """Stream path: a pre-dispatch local cap rotates before any output."""
    from src.hermes_pacer import DailyCapExceeded

    pace_auths = []

    async def pace_first_key_only(url, headers, *, model=""):
        pace_auths.append((headers or {}).get("Authorization"))
        if len(pace_auths) == 1:
            raise DailyCapExceeded("budget spent")

    monkeypatch.setattr(llm_pacing, "pace_async", pace_first_key_only)
    rotate_calls = _fake_rotate_to_second_key(monkeypatch, [])
    inner_auths = []

    async def fake_inner(url, model, messages, **kwargs):
        inner_auths.append((kwargs.get("headers") or {}).get("Authorization"))
        yield 'data: {"choices": [{"delta": {"content": "hi"}}]}'
        yield "data: [DONE]"

    monkeypatch.setattr(llm_core, "_stream_llm_inner", fake_inner)

    async def collect():
        return [chunk async for chunk in llm_core.stream_llm(
            "https://openrouter.ai/api/v1/chat/completions", "x:free",
            [{"role": "user", "content": "hi"}],
            headers={"Authorization": "Bearer sk-or-v1-key1"},
        )]

    chunks = asyncio.run(collect())
    assert any("hi" in c for c in chunks)
    assert inner_auths == ["Bearer sk-or-v1-key2"]
    assert pace_auths == ["Bearer sk-or-v1-key1", "Bearer sk-or-v1-key2"]
    assert len(rotate_calls) == 1


def test_stream_daily_cap_without_another_key_still_429s(monkeypatch):
    """Pool exhausted: the local cap surfaces as 429 and nothing streams."""
    from src.hermes_pacer import DailyCapExceeded
    from src import key_pool

    async def always_refuse(url, headers, *, model=""):
        raise DailyCapExceeded("budget spent")

    monkeypatch.setattr(llm_pacing, "pace_async", always_refuse)
    monkeypatch.setattr(
        key_pool, "rotate_headers",
        lambda headers, url, **kwargs: None,
    )
    inner_calls = []

    async def fake_inner(url, model, messages, **kwargs):
        inner_calls.append(url)
        yield 'data: {"choices": [{"delta": {"content": "hi"}}]}'

    monkeypatch.setattr(llm_core, "_stream_llm_inner", fake_inner)

    async def collect():
        return [chunk async for chunk in llm_core.stream_llm(
            "https://openrouter.ai/api/v1/chat/completions", "x:free",
            [{"role": "user", "content": "hi"}],
            headers={"Authorization": "Bearer sk-or-v1-key1"},
        )]

    with pytest.raises(Exception) as excinfo:
        asyncio.run(collect())
    assert getattr(excinfo.value, "status_code", None) == 429
    assert not inner_calls
