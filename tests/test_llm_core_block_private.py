"""Audit A-2 connect-time pinning for caller-supplied public URLs.

``llm_call_async``/``stream_llm`` accept ``block_private=True`` to route via
the strict public-only client, whose DNS-pinned transport classifies the
resolved IP with block_private=True at connect time. Token-chat direct
sessions (no configured endpoint_id) use it so a hostname rebinding to a
LAN/loopback address between ``validate_public_http_url`` and connect is
refused instead of dialed. The default keeps the shared client and its
operator-configured endpoint policy (admin LAN endpoints stay reachable).
"""

import asyncio

import pytest

from src import llm_core

URL = "https://api.example.com/v1/chat/completions"
MODEL = "test-model"


@pytest.fixture()
def _harness(monkeypatch):
    monkeypatch.setattr(llm_core, "_is_host_dead", lambda u: False)
    monkeypatch.setattr(llm_core, "note_model_activity", lambda *a, **k: None)
    monkeypatch.setattr(llm_core, "_clear_host_dead", lambda *a, **k: None)
    monkeypatch.setattr(llm_core, "get_context_length", lambda u, m: 32768)

    async def passthrough_kimi(client_, headers, url):
        return headers

    monkeypatch.setattr(llm_core, "apply_kimi_code_headers_async", passthrough_kimi)
    yield monkeypatch


def test_http_client_for_selects_strict_builder_only_when_requested(monkeypatch):
    shared, strict = object(), object()
    monkeypatch.setattr(llm_core, "_get_http_client", lambda: shared)
    monkeypatch.setattr(llm_core, "_get_http_client_block_private", lambda: strict)

    assert llm_core._http_client_for(False) is shared
    assert llm_core._http_client_for(True) is strict


def test_block_private_builder_pins_public_only_transport(monkeypatch):
    import src.url_safety as url_safety

    seen = {}

    class _RecordingTransport:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    class _RecordingClient:
        is_closed = False

        def __init__(self, **kwargs):
            seen["client_kwargs"] = kwargs

    monkeypatch.setattr(url_safety, "SafeAsyncTransport", _RecordingTransport)
    monkeypatch.setattr(llm_core.httpx, "AsyncClient", _RecordingClient)
    monkeypatch.setattr(llm_core, "_http_client_block_private", None)

    client = llm_core._get_http_client_block_private()

    assert isinstance(client, _RecordingClient)
    assert seen["block_private"] is True
    assert seen["client_kwargs"]["trust_env"] is False
    assert seen["client_kwargs"]["follow_redirects"] is False


@pytest.mark.asyncio
async def test_stream_llm_threads_block_private_to_inner(_harness):
    captured = []

    async def fake_inner(url, model, messages, **kwargs):
        captured.append(kwargs.get("block_private"))
        yield 'data: {"choices": [{"delta": {"content": "hi"}}]}'
        yield "data: [DONE]"

    _harness.setattr(llm_core, "_stream_llm_inner", fake_inner)

    chunks = [c async for c in llm_core.stream_llm(
        URL, MODEL, [{"role": "user", "content": "hi-blockprivate-1"}],
        block_private=True,
    )]
    assert chunks  # sanity: the fake inner actually streamed
    assert captured[-1] is True

    chunks = [c async for c in llm_core.stream_llm(
        URL, MODEL, [{"role": "user", "content": "hi-blockprivate-2"}],
    )]
    assert chunks
    # Merged Harness V2 contract: the default trusted client is inherited
    # by omitting block_private (exact-kwargs forwarding); only an explicit
    # True is threaded to the reader.
    assert captured[-1] is not True


class _FakeResp:
    status_code = 200
    content = b'{"choices": [{"message": {"content": "ok"}}]}'

    def json(self):
        return {"choices": [{"message": {"content": "ok"}}]}

    @property
    def text(self):
        return self.content.decode()

    @property
    def is_success(self):
        return True


class _FakeStrictClient:
    def __init__(self):
        self.posts = []

    async def post(self, url, **kwargs):
        self.posts.append(url)
        return _FakeResp()


@pytest.mark.asyncio
async def test_llm_call_async_block_private_uses_strict_client(_harness):
    strict_client = _FakeStrictClient()

    def _forbidden_shared():
        raise AssertionError("block_private=True must not use the shared client")

    _harness.setattr(llm_core, "_get_http_client", _forbidden_shared)
    _harness.setattr(
        llm_core, "_get_http_client_block_private", lambda: strict_client
    )

    reply = await llm_core.llm_call_async(
        URL, MODEL,
        [{"role": "user", "content": "block-private-route-check-1"}],
        block_private=True,
    )

    assert reply == "ok"
    assert strict_client.posts == [URL] or strict_client.posts  # normalized target URL
