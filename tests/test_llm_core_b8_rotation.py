"""B8: a 200 response carrying an error body rotates the key.

Providers like DeepSeek/OpenAI sometimes answer HTTP 200 with
``{"error": {...}}``. That is a failed key, not a dead turn:

* non-stream ``llm_call_async`` retries on the next pooled credential when
  the derived provider status / error text looks key-scoped, and raises the
  original error otherwise;
* stream ``stream_llm`` already rotates on the inner error event — these
  tests pin that the derived status for balance/quota errors is key-scoped
  (402) so the outer rotation engages.

The rotate stub is policy-faithful: it consults the real
``key_pool.is_key_scoped_failure`` instead of rotating unconditionally.
"""
import asyncio
import json

import pytest
from fastapi import HTTPException

from src import key_pool, llm_core, llm_pacing

URL = "http://localhost:11434/v1/chat/completions"
MODEL = "test-model"
KEY1 = "sk-b8-key-1111"
KEY2 = "sk-b8-key-2222"
HEADERS1 = {"Authorization": f"Bearer {KEY1}"}


class _Response:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.is_success = 200 <= status_code < 300
        self.headers = {}
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def _ok_payload():
    return {
        "id": "x",
        "model": MODEL,
        "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }


@pytest.fixture()
def policy_rotate(monkeypatch):
    """key_pool.rotate_headers stub gated by the real key-scoped policy."""
    calls = []

    def fake_rotate(headers, url, *, status=None, body=None, retry_after=None, tried=()):
        calls.append({"status": status, "body": body})
        if not key_pool.is_key_scoped_failure(status, body):
            return None
        return {"Authorization": f"Bearer {KEY2}"}

    monkeypatch.setattr(key_pool, "rotate_headers", fake_rotate)

    async def no_pace(url, headers, *, model=""):
        return 0.0

    monkeypatch.setattr(llm_pacing, "pace_async", no_pace)
    # llm_call_async caches successes by request shape; these tests share
    # URL/model/messages, so a cached "ok" from an earlier test would
    # short-circuit later ones. Disable the read side for isolation.
    monkeypatch.setattr(llm_core, "_get_cached_response", lambda key: None)
    monkeypatch.setattr(llm_core, "_get_cached_response_model", lambda key: None)
    return calls


def _run_nonstream(monkeypatch, first_payload):
    """llm_call_async where attempt 1 returns first_payload, attempt 2 succeeds."""
    posted_auths = []

    async def fake_post(client, url, headers, **kwargs):
        posted_auths.append((headers or {}).get("Authorization"))
        if len(posted_auths) == 1:
            return _Response(first_payload)
        return _Response(_ok_payload())

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware_async", fake_post)
    return posted_auths


# -- classification units ----------------------------------------------------


def test_provider_error_status_maps_balance_to_402():
    err = {"message": "The payment balance is insufficient, please recharge.",
           "type": "insufficient_balance"}
    assert llm_core._provider_stream_error_status(err, default=400) == 402


def test_provider_error_status_quota_and_auth():
    assert llm_core._provider_stream_error_status(
        {"message": "You exceeded your current quota", "type": "insufficient_quota"},
        default=400,
    ) == 402
    assert llm_core._provider_stream_error_status(
        {"message": "Incorrect API key provided", "code": "invalid_api_key"},
        default=400,
    ) == 401


def test_key_pool_markers_cover_balance_bodies():
    assert key_pool.is_key_scoped_failure(400, "insufficient_balance: recharge")
    assert key_pool.is_key_scoped_failure(400, "Your insufficient balance prevents this call")
    assert not key_pool.is_key_scoped_failure(400, "max_tokens must be positive")


# -- non-stream rotation -----------------------------------------------------


def test_nonstream_200_quota_error_rotates(monkeypatch, policy_rotate):
    posted_auths = _run_nonstream(monkeypatch, {
        "error": {
            "message": "You exceeded your current quota. Please check your plan and billing details.",
            "type": "insufficient_quota",
            "code": "insufficient_quota",
        }
    })
    result = asyncio.run(llm_core.llm_call_async(
        URL, MODEL, [{"role": "user", "content": "hi"}],
        headers=dict(HEADERS1), max_retries=3, stream=False,
    ))
    assert result == "ok"
    assert posted_auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]
    assert policy_rotate and policy_rotate[0]["status"] == 402


def test_nonstream_200_balance_error_rotates(monkeypatch, policy_rotate):
    posted_auths = _run_nonstream(monkeypatch, {
        "error": {
            "message": "The payment balance is insufficient, please recharge.",
            "type": "insufficient_balance",
        }
    })
    result = asyncio.run(llm_core.llm_call_async(
        URL, MODEL, [{"role": "user", "content": "hi"}],
        headers=dict(HEADERS1), max_retries=3, stream=False,
    ))
    assert result == "ok"
    assert posted_auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]
    assert policy_rotate and policy_rotate[0]["status"] == 402
    assert "insufficient" in policy_rotate[0]["body"]


def test_nonstream_200_auth_error_rotates(monkeypatch, policy_rotate):
    posted_auths = _run_nonstream(monkeypatch, {
        "error": {
            "message": "Incorrect API key provided: sk-old",
            "type": "invalid_request_error",
            "code": "invalid_api_key",
        }
    })
    result = asyncio.run(llm_core.llm_call_async(
        URL, MODEL, [{"role": "user", "content": "hi"}],
        headers=dict(HEADERS1), max_retries=3, stream=False,
    ))
    assert result == "ok"
    assert posted_auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]
    assert policy_rotate and policy_rotate[0]["status"] == 401


def test_nonstream_200_validation_error_does_not_rotate(monkeypatch, policy_rotate):
    posted_auths = _run_nonstream(monkeypatch, {
        "error": {
            "message": "`max_tokens` must be a positive integer",
            "type": "invalid_request_error",
            "code": "invalid_value",
        }
    })
    with pytest.raises(HTTPException) as exc:
        asyncio.run(llm_core.llm_call_async(
            URL, MODEL, [{"role": "user", "content": "hi"}],
            headers=dict(HEADERS1), max_retries=3, stream=False,
        ))
    assert exc.value.status_code == 400
    assert "max_tokens" in exc.value.detail
    assert posted_auths == [f"Bearer {KEY1}"]  # one attempt, no rotation


# -- stream rotation (generic OpenAI-compat branch) --------------------------


class _FakeResp:
    status_code = 200

    def __init__(self, lines):
        self._lines = lines

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    async def aread(self):
        return b""


class _FakeStreamCtx:
    def __init__(self, resp):
        self._resp = resp

    async def __aenter__(self):
        return self._resp

    async def __aexit__(self, *a):
        return False


class _FakeClient:
    """Serves the balance error on attempt 1, a normal answer on attempt 2."""

    def __init__(self):
        self.attempts = []
        self.stream_calls = 0

    def stream(self, method, url, **kw):
        headers = kw.get("headers") or {}
        self.attempts.append(headers.get("Authorization"))
        self.stream_calls += 1
        if self.stream_calls == 1:
            lines = [
                'data: {"error": {"message": "The payment balance is insufficient, '
                'please recharge.", "type": "insufficient_balance"}}',
            ]
        else:
            lines = [
                'data: {"choices": [{"delta": {"content": "hello"}}]}',
                "data: [DONE]",
            ]
        return _FakeStreamCtx(_FakeResp(lines))


def test_stream_200_balance_error_rotates_and_restarts(monkeypatch, policy_rotate):
    client = _FakeClient()
    monkeypatch.setattr(llm_core, "_get_http_client", lambda: client)
    monkeypatch.setattr(llm_core, "_is_host_dead", lambda u: False)
    monkeypatch.setattr(llm_core, "note_model_activity", lambda *a, **k: None)
    monkeypatch.setattr(llm_core, "_clear_host_dead", lambda *a, **k: None)
    monkeypatch.setattr(llm_core, "get_context_length", lambda u, m: 32768)

    async def passthrough_kimi(client_, headers, url):
        return headers

    monkeypatch.setattr(llm_core, "apply_kimi_code_headers_async", passthrough_kimi)

    async def run():
        return [c async for c in llm_core.stream_llm(
            URL, MODEL, [{"role": "user", "content": "hi"}],
            headers=dict(HEADERS1),
        )]

    chunks = asyncio.run(run())
    text = "".join(chunks)
    assert "hello" in text
    assert client.attempts == [f"Bearer {KEY1}", f"Bearer {KEY2}"]
    assert policy_rotate and policy_rotate[0]["status"] == 402
