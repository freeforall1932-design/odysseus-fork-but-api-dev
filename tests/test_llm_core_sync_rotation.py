"""B7: the sync ``llm_call`` rotates pooled keys like ``llm_call_async``.

The sync path (scheduled/background callers) used to be single-shot: a 429
from the serving key killed the call even when the endpoint had other
healthy pooled credentials. It now runs the same retry/rotation loop as
the async path while keeping the sync exception contract (HTTP failures
surface as 502 carrying the upstream status/body).
"""
import json

import httpx
import pytest
from fastapi import HTTPException

from src import key_pool, llm_core

URL = "http://localhost:11434/v1/chat/completions"
MODEL = "test-model"
KEY1 = "sk-b7-key-1111"
KEY2 = "sk-b7-key-2222"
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
    # llm_call caches successes by request shape; these tests share
    # URL/model/messages, so a cached "ok" from an earlier test would
    # short-circuit later ones. Disable the read side for isolation.
    monkeypatch.setattr(llm_core, "_get_cached_response", lambda key: None)
    monkeypatch.setattr(llm_core, "_get_cached_response_model", lambda key: None)
    monkeypatch.setattr(llm_core.LLMConfig, "RETRY_DELAY", 0)
    return calls


def _run_sync(monkeypatch, first_response):
    """llm_call where attempt 1 returns first_response, attempt 2 succeeds."""
    posted_auths = []

    def fake_post(url, headers=None, json=None, timeout=None):
        posted_auths.append((headers or {}).get("Authorization"))
        if len(posted_auths) == 1:
            return first_response
        return _Response(_ok_payload())

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware", fake_post)
    return posted_auths


def _call_sync():
    return llm_core.llm_call(
        URL, MODEL, [{"role": "user", "content": "hi"}], headers=dict(HEADERS1)
    )


# -- HTTP-status rotation ----------------------------------------------------

def test_sync_429_rotates_to_next_pooled_key(monkeypatch, policy_rotate):
    posted_auths = _run_sync(monkeypatch, _Response(
        {"error": {"message": "rate limited"}}, status_code=429,
    ))
    assert _call_sync() == "ok"
    assert posted_auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]
    assert policy_rotate and policy_rotate[0]["status"] == 429


def test_sync_401_rotates_to_next_pooled_key(monkeypatch, policy_rotate):
    posted_auths = _run_sync(monkeypatch, _Response(
        {"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}},
        status_code=401,
    ))
    assert _call_sync() == "ok"
    assert posted_auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]


# -- 200-with-error-body rotation (B8 parity) --------------------------------

def test_sync_200_quota_error_rotates(monkeypatch, policy_rotate):
    posted_auths = _run_sync(monkeypatch, _Response({
        "error": {
            "message": "You exceeded your current quota. Please check your plan and billing details.",
            "type": "insufficient_quota",
            "code": "insufficient_quota",
        }
    }))
    assert _call_sync() == "ok"
    assert posted_auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]
    assert policy_rotate and policy_rotate[0]["status"] == 402


def test_sync_200_auth_error_rotates(monkeypatch, policy_rotate):
    posted_auths = _run_sync(monkeypatch, _Response({
        "error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}
    }))
    assert _call_sync() == "ok"
    assert posted_auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]
    assert policy_rotate and policy_rotate[0]["status"] == 401


# -- no-rotation paths keep the sync contract --------------------------------

def test_sync_non_key_scoped_400_does_not_rotate(monkeypatch, policy_rotate):
    posted_auths = _run_sync(monkeypatch, _Response(
        {"error": {"message": "`max_tokens` must be positive"}}, status_code=400,
    ))
    with pytest.raises(HTTPException) as exc:
        _call_sync()
    assert exc.value.status_code == 502
    assert "-> 400:" in exc.value.detail
    assert posted_auths == [f"Bearer {KEY1}"]


def test_sync_503_retries_same_key_then_502(monkeypatch, policy_rotate):
    posted_auths = []

    def always_503(url, headers=None, json=None, timeout=None):
        posted_auths.append((headers or {}).get("Authorization"))
        return _Response({"error": {"message": "down"}}, status_code=503)

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware", always_503)
    with pytest.raises(HTTPException) as exc:
        _call_sync()
    assert exc.value.status_code == 502
    assert "-> 503:" in exc.value.detail
    assert posted_auths == [f"Bearer {KEY1}"] * llm_core.LLMConfig.MAX_RETRIES


def test_sync_connection_error_raises_502_without_retry(monkeypatch, policy_rotate):
    posted_auths = []

    def refused(url, headers=None, json=None, timeout=None):
        posted_auths.append((headers or {}).get("Authorization"))
        raise httpx.ConnectError(
            "refused", request=httpx.Request("POST", URL),
        )

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware", refused)
    with pytest.raises(HTTPException) as exc:
        _call_sync()
    assert exc.value.status_code == 502
    assert "POST" in exc.value.detail and "failed" in exc.value.detail
    assert posted_auths == [f"Bearer {KEY1}"]


def test_sync_fallback_rotates_within_primary_candidate(monkeypatch, policy_rotate):
    posted_auths = _run_sync(monkeypatch, _Response(
        {"error": {"message": "rate limited"}}, status_code=429,
    ))
    result = llm_core.llm_call_with_fallback(
        [(URL, MODEL, dict(HEADERS1)), (URL, MODEL, {"Authorization": f"Bearer {KEY2}"})],
        [{"role": "user", "content": "hi"}],
    )
    assert result == "ok"
    # Rotation inside the primary candidate sufficed: no third attempt was
    # spent re-entering ``llm_call`` for the second candidate.
    assert posted_auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]
