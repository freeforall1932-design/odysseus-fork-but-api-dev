"""End-to-end router test against a local OpenAI-compatible stub.

Proves the real LiteLLM path (not the degraded one): the pacer waits the
NVIDIA minimum interval before dispatch, and a `429` with `num_retries=0`
fails immediately instead of retrying and burning quota.

Skipped when litellm is not installed or is below the security pin — the
degraded path is covered by ``tests/test_hermes_router.py``.
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from src.hermes_pacer import describe_registry, litellm_version_ok


def _litellm_version():
    try:
        from importlib.metadata import version
        return version("litellm")
    except Exception:
        return None


_VERSION = _litellm_version()
pytestmark = pytest.mark.skipif(
    not litellm_version_ok(_VERSION),
    reason=f"litellm>=1.100.4 required (found {_VERSION})",
)


class _Stub(BaseHTTPRequestHandler):
    calls: list = []

    def log_message(self, *args):  # keep pytest output clean
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, {"data": [{"id": "moonshotai/kimi-k3.1-pro"},
                                  {"id": "nvidia/nemotron-3-ultra-550b-a55b"}]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        self.rfile.read(length)
        _Stub.calls.append(time.monotonic())
        if len(_Stub.calls) > 1:
            self._send(429, {"error": {"message": "rate limited",
                                       "type": "rate_limit_error"}})
            return
        self._send(200, {
            "id": "stub-1", "object": "chat.completion", "created": 0, "model": "stub",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "STUB-OK"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        })


@pytest.fixture()
def stub_router(monkeypatch):
    _Stub.calls = []
    server = HTTPServer(("127.0.0.1", 0), _Stub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]

    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-stub-key-for-tests")
    monkeypatch.delenv("NVIDIA_API_KEY_2", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    from src import hermes_models
    original = hermes_models.build_deployments

    def patched(nvidia_keys, openrouter_key, openrouter_daily_cap, *, tiers=("A", "B", "C")):
        deployments, fallbacks = original(nvidia_keys, openrouter_key,
                                          openrouter_daily_cap, tiers=tiers)
        for dep in deployments:
            if dep["litellm_params"].get("api_base") == hermes_models.NVIDIA_BASE_URL:
                dep["litellm_params"]["api_base"] = f"http://127.0.0.1:{port}/v1"
        return deployments, fallbacks

    monkeypatch.setattr(hermes_models, "build_deployments", patched)

    from src.hermes_router import HermesRouter
    router = HermesRouter(tiers=("C",))
    yield router, port
    server.shutdown()
    server.server_close()


def test_router_dispatches_through_litellm(stub_router):
    router, _port = stub_router
    assert router.degraded is False, router._router_error
    assert router.router is not None
    reply = asyncio.run(router.complete("hermes-tier-c",
                                       [{"role": "user", "content": "hello"}]))
    assert reply.strip() == "STUB-OK"
    assert len(_Stub.calls) == 1


def test_429_does_not_retry_and_pacer_paced_the_dispatch(stub_router):
    router, _port = stub_router

    async def two_calls():
        first = await router.complete("hermes-tier-c", [{"role": "user", "content": "a"}])
        started = time.monotonic()
        error = None
        try:
            await router.complete("hermes-tier-c", [{"role": "user", "content": "b"}])
        except Exception as exc:  # RateLimitError from litellm
            error = exc
        return first, error, time.monotonic() - started

    first, error, elapsed = asyncio.run(two_calls())
    assert first.strip() == "STUB-OK"
    assert error is not None, "a 429 must surface, not be swallowed"
    # num_retries=0: exactly two dispatches, no retry storm.
    assert len(_Stub.calls) == 2
    # The pacer made the second dispatch wait the NVIDIA minimum interval.
    assert elapsed >= 1.55, f"second dispatch was not paced: {elapsed:.2f}s"
    assert len(_Stub.calls) == 2, "retries burned extra dispatches"

    registry = describe_registry()
    waited = sum(info["total_waited_seconds"] for info in registry.values())
    assert waited >= 1.0


def test_describe_reports_litellm_active(stub_router):
    router, _port = stub_router
    described = router.describe()
    assert described["degraded"] is False
    assert described["litellm"]["installed"] is True
    assert described["litellm"]["ok"] is True
    assert described["ready"] is True
    assert "nvapi-stub-key-for-tests" not in json.dumps(described)


def test_router_enables_native_hard_limits(stub_router):
    """rpm/rpd are routing weights unless the pre-call check is on."""
    router, _port = stub_router
    from src.hermes_router import PRECALL_CHECKS

    assert "enforce_model_rate_limits" in PRECALL_CHECKS
    described = router.describe()
    assert described["hard_limits"]["pre_call_checks"] == list(PRECALL_CHECKS)
    assert described["hard_limits"]["num_retries"] == 0


# --------------------------------------------------------------------------- E1: rpd is a hard limit
class _AlwaysOK(BaseHTTPRequestHandler):
    """A stub that always answers 200 and counts dispatches."""

    calls: list = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        self.rfile.read(length)
        _AlwaysOK.calls.append(time.monotonic())
        body = json.dumps({
            "id": "stub-rpd", "object": "chat.completion", "created": 0, "model": "stub",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "OK"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_rpd_is_enforced_by_litellm_before_dispatch():
    """Spending a tiny pre-call rpd budget: the refusal is LiteLLM's, not ours.

    This is the open E1 item. The deployment is given ``rpd: 2`` and the
    pre-call check ``enforce_model_rate_limits``; the third completion must
    raise a LiteLLM ``RateLimitError`` mentioning the RPD limit, and the
    provider stub must never see a third request.
    """
    from litellm import Router

    _AlwaysOK.calls = []
    server = HTTPServer(("127.0.0.1", 0), _AlwaysOK)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        router = Router(
            model_list=[{
                "model_name": "stub-rpd",
                "litellm_params": {
                    "model": "openai/stub-rpd-model",
                    "api_base": f"http://127.0.0.1:{port}/v1",
                    "api_key": "sk-test-rpd",
                    "rpm": 1000,
                    "rpd": 2,
                    "daily_reset_time": "00:00",
                },
                "model_info": {"id": "stub-rpd-id"},
            }],
            fallbacks=[],
            num_retries=0,
            optional_pre_call_checks=["enforce_model_rate_limits"],
        )

        async def spend():
            out = []
            for _ in range(3):
                try:
                    resp = await router.acompletion(
                        model="stub-rpd", messages=[{"role": "user", "content": "hi"}])
                    out.append(("ok", resp.choices[0].message.content))
                except Exception as exc:  # RateLimitError from the pre-call check
                    out.append(("error", type(exc).__name__, str(exc)))
            return out

        results = asyncio.run(spend())
        assert results[0][0] == "ok" and results[1][0] == "ok"
        assert results[2][0] == "error"
        assert "RateLimit" in results[2][1]
        assert "RPD" in results[2][2] and "limit=2" in results[2][2]
        # The pre-call refusal happened BEFORE dispatch: only two requests
        # reached the provider.
        assert len(_AlwaysOK.calls) == 2
    finally:
        server.shutdown()
        server.server_close()
