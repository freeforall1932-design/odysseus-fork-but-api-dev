"""B5: stream key rotation emits a lightweight ``resumed`` event.

Mid-answer failure -> the next key continues from the partial text and the
stream carries ``{"type": "resumed", "continued": true}`` between the two
segments. A pre-output failure restarts instead (``continued: false``).
No rotation -> no event. The frontend renders a subtle role-line marker
for the event (statically asserted at the bottom of this file).
"""
import asyncio
import json
from pathlib import Path

import pytest

from src import key_pool, llm_core, llm_pacing

ROOT = Path(__file__).resolve().parents[1]
URL = "http://localhost:11434/v1/chat/completions"
MODEL = "test-model"
KEY1 = "sk-b5-key-1111"
KEY2 = "sk-b5-key-2222"
HEADERS1 = {"Authorization": f"Bearer {KEY1}"}

BALANCE_ERROR = (
    'data: {"error": {"message": "The payment balance is insufficient, '
    'please recharge.", "type": "insufficient_balance"}}'
)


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


@pytest.fixture()
def _harness(monkeypatch):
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
    return monkeypatch


def _collect(monkeypatch, scripts):
    client = _FakeClient(scripts)
    monkeypatch.setattr(llm_core, "_get_http_client", lambda: client)

    async def run():
        return [c async for c in llm_core.stream_llm(
            URL, MODEL, [{"role": "user", "content": "hi"}],
            headers=dict(HEADERS1),
        )]

    return client, asyncio.run(run())


def _resumed_events(chunks):
    events = []
    for chunk in chunks:
        for line in chunk.splitlines():
            if line.startswith("data:"):
                try:
                    obj = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict) and obj.get("type") == "resumed":
                    events.append(obj)
    return events


def test_mid_answer_rotation_emits_resumed_continued(_harness):
    client, chunks = _collect(_harness, [
        [
            'data: {"choices": [{"delta": {"content": "Hello "}}]}',
            BALANCE_ERROR,
        ],
        [
            'data: {"choices": [{"delta": {"content": "world"}}]}',
            "data: [DONE]",
        ],
    ])

    events = _resumed_events(chunks)
    assert events == [{"type": "resumed", "continued": True}]
    # Ordering: partial text, then the resumed marker, then the continuation.
    text = "".join(chunks)
    assert text.index("Hello ") < text.index('"resumed"') < text.index("world")
    # The continuation replays the partial as an assistant prefill.
    second_messages = client.payloads[1]["messages"]
    assert second_messages[-1] == {"role": "assistant", "content": "Hello "}
    assert client.auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]


def test_pre_output_rotation_emits_resumed_not_continued(_harness):
    client, chunks = _collect(_harness, [
        [BALANCE_ERROR],
        [
            'data: {"choices": [{"delta": {"content": "hi"}}]}',
            "data: [DONE]",
        ],
    ])

    assert _resumed_events(chunks) == [{"type": "resumed", "continued": False}]
    # Restart: the original messages go out unchanged (no prefill appended).
    second_messages = client.payloads[1]["messages"]
    assert second_messages[-1]["role"] == "user"
    assert client.auths == [f"Bearer {KEY1}", f"Bearer {KEY2}"]


def test_no_rotation_no_resumed_event(_harness):
    _client, chunks = _collect(_harness, [
        [
            'data: {"choices": [{"delta": {"content": "hi"}}]}',
            "data: [DONE]",
        ],
    ])
    assert _resumed_events(chunks) == []
    assert any("hi" in c for c in chunks)


# -- frontend marker (static) -------------------------------------------------


def test_chat_js_handles_resumed_events():
    chat_js = (ROOT / "static/js/chat.js").read_text(encoding="utf-8")
    # Both stream consumers (live + replay) handle the event.
    assert chat_js.count("json.type === 'resumed'") == 2
    assert "_markKeyResumed" in chat_js
    assert "continued on another key" in chat_js
    assert "retried on another key" in chat_js
    # The marker span survives role-label rewrites via _setRoleModelLabel.
    assert "resumedSpan" in chat_js


def test_role_marker_css_exists():
    css = (ROOT / "static/css/01-agent-chat.css").read_text(encoding="utf-8")
    assert ".key-resumed-marker" in css
