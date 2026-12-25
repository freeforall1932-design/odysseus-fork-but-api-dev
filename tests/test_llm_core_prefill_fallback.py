"""B3/B4: providers that reject a prefilled assistant turn.

B3 — a continuation attempt refused with a 4xx naming the prefill marks the
endpoint (``key_pool.supports_assistant_prefill``), surfaces the *original*
failure once instead of the confusing prefill 4xx, and later requests skip
the continuation attempt entirely.

B4 — opt-in per endpoint (``key_pool.set_prefill_buffer_tokens``): when
prefill is unsupported, hold the first N token chunks before flushing so a
failure can restart invisibly. Endpoints that accept prefill never buffer,
so their latency is unchanged.
"""
import asyncio
import json

import pytest

from src import key_pool, llm_core, llm_pacing

URL = "http://localhost:11434/v1/chat/completions"
MODEL = "test-model"
KEY1 = "sk-b34-key-1111"
KEY2 = "sk-b34-key-2222"
HEADERS1 = {"Authorization": f"Bearer {KEY1}"}

BALANCE_ERROR = (
    'data: {"error": {"message": "The payment balance is insufficient, '
    'please recharge.", "type": "insufficient_balance"}}'
)
PREFILL_ERROR = 'data: ' + json.dumps({"error": {
    "message": "This model does not support an assistant prefill turn",
    "type": "invalid_request_error",
    "status": 400,
}})


def _delta(text):
    return 'data: ' + json.dumps({"choices": [{"delta": {"content": text}}]})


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
    """Serves per-attempt line scripts; records auth header + payload."""

    def __init__(self, scripts):
        self._scripts = scripts
        self.auths = []
        self.payloads = []

    def stream(self, method, url, **kw):
        headers = kw.get("headers") or {}
        self.auths.append(headers.get("Authorization"))
        self.payloads.append(kw.get("json") or {})
        lines = self._scripts[min(len(self.auths) - 1, len(self._scripts) - 1)]
        return _FakeStreamCtx(_FakeResp(lines))


class _GatedResp:
    status_code = 200

    def __init__(self, lines, gate):
        self._lines = lines
        self._gate = gate

    async def aiter_lines(self):
        yield self._lines[0]
        await self._gate.wait()
        for line in self._lines[1:]:
            yield line

    async def aread(self):
        return b""


class _GatedClient(_FakeClient):
    def __init__(self, scripts, gate):
        super().__init__(scripts)
        self._gate = gate

    def stream(self, method, url, **kw):
        headers = kw.get("headers") or {}
        self.auths.append(headers.get("Authorization"))
        self.payloads.append(kw.get("json") or {})
        lines = self._scripts[min(len(self.auths) - 1, len(self._scripts) - 1)]
        return _FakeStreamCtx(_GatedResp(lines, self._gate))


@pytest.fixture()
def _harness(monkeypatch):
    key_pool.reset()

    def fake_rotate(headers, url, *, status=None, body=None, retry_after=None, tried=()):
        if not key_pool.is_key_scoped_failure(status, body):
            return None
        return {"Authorization": f"Bearer {KEY2}"}

    monkeypatch.setattr(key_pool, "rotate_headers", fake_rotate)

    async def no_pace(url, headers, *, model=""):
        return 0.0

    monkeypatch.setattr(llm_pacing, "pace_async", no_pace)
    monkeypatch.setattr(llm_core, "_is_host_dead", lambda u: False)
    monkeypatch.setattr(llm_core, "note_model_activity", lambda *a, **k: None)
    monkeypatch.setattr(llm_core, "_clear_host_dead", lambda *a, **k: None)
    monkeypatch.setattr(llm_core, "get_context_length", lambda u, m: 32768)

    async def passthrough_kimi(client_, headers, url):
        return headers

    monkeypatch.setattr(llm_core, "apply_kimi_code_headers_async", passthrough_kimi)
    yield monkeypatch
    key_pool.reset()


def _collect(monkeypatch, scripts):
    client = _FakeClient(scripts)
    monkeypatch.setattr(llm_core, "_get_http_client", lambda: client)

    async def run():
        return [c async for c in llm_core.stream_llm(
            URL, MODEL, [{"role": "user", "content": "hi"}],
            headers=dict(HEADERS1),
        )]

    return client, asyncio.run(run())


def _delta_text(chunks):
    text = ""
    for chunk in chunks:
        for line in str(chunk).splitlines():
            text += llm_core._stream_delta_text(line)
    return text


def _resumed_events(chunks):
    events = []
    for chunk in chunks:
        for line in str(chunk).splitlines():
            if line.startswith("data:"):
                try:
                    obj = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict) and obj.get("type") == "resumed":
                    events.append(obj)
    return events


# -- B3 ------------------------------------------------------------------------


def test_prefill_rejection_surfaces_original_error_and_marks_endpoint(_harness):
    client, chunks = _collect(_harness, [
        [_delta("Hello "), BALANCE_ERROR],
        [PREFILL_ERROR],
    ])

    joined = "".join(chunks)
    # The continuation really was attempted with the prefill...
    assert client.auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]
    assert client.payloads[1]["messages"][-1] == {"role": "assistant", "content": "Hello "}
    # ...the original balance failure surfaces exactly once...
    assert joined.count("event: error") == 1
    assert "payment balance" in joined
    # ...and the confusing prefill 4xx never reaches the user.
    assert "assistant prefill" not in joined
    # The endpoint is remembered as refusing prefill.
    assert key_pool.supports_assistant_prefill(URL) is False


def test_marked_endpoint_skips_continuation_next_run(_harness):
    key_pool.mark_prefill_unsupported(URL)
    client, chunks = _collect(_harness, [
        [_delta("Hello "), BALANCE_ERROR],
        [_delta("world"), "data: [DONE]"],
    ])

    joined = "".join(chunks)
    # No second attempt: the failure surfaces immediately on the first key.
    assert client.auths == [f"Bearer {KEY1}"]
    assert _delta_text(chunks) == "Hello "
    assert "payment balance" in joined


# -- B4 ------------------------------------------------------------------------


def test_buffered_failure_restarts_invisibly_without_duplication(_harness):
    key_pool.mark_prefill_unsupported(URL)
    key_pool.set_prefill_buffer_tokens(URL, 3)
    client, chunks = _collect(_harness, [
        [_delta("Hello "), _delta("brave "), BALANCE_ERROR],
        [_delta("Fresh "), _delta("answer"), "data: [DONE]"],
    ])

    # Held-back text was never shown: only the restarted answer appears.
    assert _delta_text(chunks) == "Fresh answer"
    # Restarted cleanly: original messages, no assistant prefill appended.
    assert client.payloads[1]["messages"][-1]["role"] == "user"
    assert client.auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]
    assert _resumed_events(chunks) == [{"type": "resumed", "continued": False}]


def test_buffer_flushes_on_completion_below_threshold(_harness):
    key_pool.mark_prefill_unsupported(URL)
    key_pool.set_prefill_buffer_tokens(URL, 5)
    _client, chunks = _collect(_harness, [
        [_delta("One"), _delta("Two"), "data: [DONE]"],
    ])

    joined = "".join(chunks)
    assert _delta_text(chunks) == "OneTwo"
    assert joined.index("One") < joined.index("Two") < joined.index("[DONE]")


def test_buffer_flush_mid_stream_preserves_order(_harness):
    key_pool.mark_prefill_unsupported(URL)
    key_pool.set_prefill_buffer_tokens(URL, 2)
    _client, chunks = _collect(_harness, [
        [_delta("A"), _delta("B"), _delta("C"), "data: [DONE]"],
    ])

    joined = "".join(chunks)
    assert _delta_text(chunks) == "ABC"
    assert joined.index("A") < joined.index("B") < joined.index("C")


def test_supported_endpoint_never_buffers(_harness):
    # Buffer opted in but endpoint accepts prefill: continuation as before.
    key_pool.set_prefill_buffer_tokens(URL, 3)
    client, chunks = _collect(_harness, [
        [_delta("Hello "), BALANCE_ERROR],
        [_delta("world"), "data: [DONE]"],
    ])

    assert client.payloads[1]["messages"][-1] == {"role": "assistant", "content": "Hello "}
    assert _delta_text(chunks) == "Hello world"
    assert key_pool.supports_assistant_prefill(URL) is True


def test_buffer_holds_chunks_until_threshold(_harness):
    key_pool.mark_prefill_unsupported(URL)
    key_pool.set_prefill_buffer_tokens(URL, 3)
    gate = asyncio.Event()
    client = _GatedClient([[_delta("one"), _delta("two"), _delta("three"), "data: [DONE]"]], gate)
    _harness.setattr(llm_core, "_get_http_client", lambda: client)

    async def run():
        collected = []

        async def consume():
            async for chunk in llm_core.stream_llm(
                URL, MODEL, [{"role": "user", "content": "hi"}],
                headers=dict(HEADERS1),
            ):
                collected.append(chunk)

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.1)
        assert collected == []  # first chunk still held back
        gate.set()
        await task
        return collected

    chunks = asyncio.run(run())
    assert _delta_text(chunks) == "onetwothree"


def test_supported_endpoint_streams_immediately_despite_buffer_setting(_harness):
    key_pool.set_prefill_buffer_tokens(URL, 3)
    gate = asyncio.Event()
    client = _GatedClient([[_delta("one"), _delta("two"), _delta("three"), "data: [DONE]"]], gate)
    _harness.setattr(llm_core, "_get_http_client", lambda: client)

    async def run():
        collected = []

        async def consume():
            async for chunk in llm_core.stream_llm(
                URL, MODEL, [{"role": "user", "content": "hi"}],
                headers=dict(HEADERS1),
            ):
                collected.append(chunk)

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.1)
        assert any("one" in c for c in collected)  # streamed without waiting
        gate.set()
        await task
        return collected

    chunks = asyncio.run(run())
    assert _delta_text(chunks) == "onetwothree"


# -- key_pool facts ------------------------------------------------------------


def test_prefill_facts_default_and_scoped_per_endpoint():
    other = URL + "/other"
    key_pool.reset()
    try:
        assert key_pool.supports_assistant_prefill(URL) is True
        assert key_pool.prefill_buffer_tokens(URL) == 0

        key_pool.mark_prefill_unsupported(URL)
        assert key_pool.supports_assistant_prefill(URL) is False
        assert key_pool.supports_assistant_prefill(other) is True

        key_pool.set_prefill_buffer_tokens(URL, 4)
        assert key_pool.prefill_buffer_tokens(URL) == 4
        key_pool.set_prefill_buffer_tokens(URL, -2)
        assert key_pool.prefill_buffer_tokens(URL) == 0

        key_pool.reset(other)
        assert key_pool.supports_assistant_prefill(URL) is False

        key_pool.reset()
        assert key_pool.supports_assistant_prefill(URL) is True
        assert key_pool.prefill_buffer_tokens(URL) == 0
    finally:
        key_pool.reset()
