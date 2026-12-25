"""B6: usage events carry the masked id of the key that served the turn.

The masking matches the provider pool card (``key_pool.mask_key``) so the
message meta and the card always agree on a key's identifier. The full
credential must never appear in a stream chunk.
"""
import asyncio
import json

import pytest

from src import key_pool, llm_core

KEY = "sk-b6-serving-key-1234"


# -- helper unit tests -------------------------------------------------------


def test_annotate_usage_key_from_bearer():
    usage = {"input_tokens": 3}
    llm_core._annotate_usage_key(usage, {"Authorization": f"Bearer {KEY}"})
    assert usage["key_masked"] == key_pool.mask_key(KEY)
    assert KEY not in usage["key_masked"]


def test_annotate_usage_key_from_x_api_key():
    usage = {}
    llm_core._annotate_usage_key(usage, {"x-api-key": KEY})
    assert usage["key_masked"] == key_pool.mask_key(KEY)


@pytest.mark.parametrize("headers", [None, {}, {"Content-Type": "application/json"}])
def test_annotate_usage_key_without_credential_adds_nothing(headers):
    usage = {"input_tokens": 1}
    llm_core._annotate_usage_key(usage, headers)
    assert usage == {"input_tokens": 1}


def test_annotate_usage_key_never_raises_on_garbage():
    usage = {"input_tokens": 1}
    llm_core._annotate_usage_key(usage, "not-a-dict")
    assert usage == {"input_tokens": 1}


# -- end-to-end through the Ollama streaming branch --------------------------


class _FakeResp:
    status_code = 200

    async def aiter_lines(self):
        yield json.dumps({"model": "llama3.2", "message": {"content": "hi"}, "done": False})
        yield json.dumps({"model": "llama3.2", "message": {"content": ""}, "done": True,
                          "prompt_eval_count": 11, "eval_count": 7})

    async def aread(self):
        return b""


class _FakeStreamCtx:
    async def __aenter__(self):
        return _FakeResp()

    async def __aexit__(self, *a):
        return False


class _FakeClient:
    def stream(self, method, url, **kw):
        return _FakeStreamCtx()


def _usage_payloads(chunks):
    payloads = []
    for chunk in chunks:
        for line in chunk.splitlines():
            if line.startswith("data:"):
                try:
                    obj = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                if obj.get("type") == "usage":
                    payloads.append(obj["data"])
    return payloads


def _stream_ollama(monkeypatch, headers):
    monkeypatch.setattr(llm_core, "_get_http_client", lambda: _FakeClient())
    monkeypatch.setattr(llm_core, "_is_host_dead", lambda u: False)
    monkeypatch.setattr(llm_core, "note_model_activity", lambda *a, **k: None)
    monkeypatch.setattr(llm_core, "_clear_host_dead", lambda *a, **k: None)
    monkeypatch.setattr(llm_core, "get_context_length", lambda u, m: 32768)

    async def run():
        return [c async for c in llm_core.stream_llm(
            "http://localhost:11434", "llama3.2",
            [{"role": "user", "content": "hi"}],
            headers=headers,
        )]

    return asyncio.run(run())


def test_stream_usage_event_carries_masked_serving_key(monkeypatch):
    chunks = _stream_ollama(monkeypatch, {"Authorization": f"Bearer {KEY}"})
    usages = _usage_payloads(chunks)
    assert usages, chunks
    assert usages[-1]["key_masked"] == key_pool.mask_key(KEY)
    assert all(KEY not in c for c in chunks)  # full key never emitted


def test_stream_usage_event_without_key_has_no_key_masked(monkeypatch):
    chunks = _stream_ollama(monkeypatch, None)
    usages = _usage_payloads(chunks)
    assert usages, chunks
    assert "key_masked" not in usages[-1]
