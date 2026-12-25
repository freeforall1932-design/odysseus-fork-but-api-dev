"""Key pool: rotation policy, cooldowns, header swap and endpoint integration."""
import asyncio
import json

import pytest

from core.database import ModelEndpoint, ProviderKey, engine, get_db_session
from src import key_pool


ENDPOINT_ID = "ep-pool-test"
PRIMARY = "sk-primary-0001"
SECOND = "sk-second-0002"
THIRD = "sk-third-0003"


@pytest.fixture(autouse=True)
def _tables():
    ProviderKey.__table__.create(bind=engine, checkfirst=True)
    ModelEndpoint.__table__.create(bind=engine, checkfirst=True)
    key_pool.reset()
    _cleanup()
    with get_db_session() as db:
        db.add(ModelEndpoint(
            id=ENDPOINT_ID,
            name="Pooled provider",
            base_url="https://api.example.test/v1",
            api_key=PRIMARY,
            is_enabled=True,
        ))
    yield
    key_pool.reset()
    _cleanup()


def _cleanup():
    with get_db_session() as db:
        db.query(ProviderKey).filter(ProviderKey.endpoint_id == ENDPOINT_ID).delete()
        db.query(ModelEndpoint).filter(ModelEndpoint.id == ENDPOINT_ID).delete()


# --------------------------------------------------------------------------- policy


def test_cooldown_is_key_scoped_and_status_aware():
    assert key_pool.cooldown_for_status(401) == key_pool._INVALID_KEY_COOLDOWN
    assert key_pool.cooldown_for_status(402) == key_pool._QUOTA_EXHAUSTED_COOLDOWN
    assert key_pool.cooldown_for_status(429) == key_pool._RATE_LIMIT_COOLDOWN
    # Provider problems must not burn the next key's quota.
    assert key_pool.cooldown_for_status(500) == 0
    assert key_pool.cooldown_for_status(503) == 0
    assert not key_pool.is_key_scoped_failure(500)
    assert key_pool.is_key_scoped_failure(429)
    assert key_pool.is_key_scoped_failure(403, "insufficient_quota")


def test_retry_after_is_honored_and_clamped():
    assert key_pool.cooldown_for_status(429, retry_after=12) == 12
    assert key_pool.cooldown_for_status(429, retry_after=10 ** 9) == key_pool._MAX_COOLDOWN
    assert key_pool.parse_retry_after("30") == 30
    assert key_pool.parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") is None
    assert key_pool.parse_retry_after(None) is None


def test_masking_never_reveals_the_key():
    masked = key_pool.mask_key(SECOND)
    assert SECOND not in masked
    assert masked.startswith("sk-sec") and masked.endswith("0002")
    assert key_pool.mask_key("short") == "s…"
    assert key_pool.mask_key("") == ""
    # Short credentials (≤12 chars) must not leak first6…last4 — that would
    # expose most of the secret. One leading character only.
    short_masked = key_pool.mask_key("0123456789")
    assert short_masked == "0…"
    assert "123456789" not in short_masked
    assert key_pool.mask_key("0123456789abc") == "012345…9abc"  # 13 chars: full mask resumes


# --------------------------------------------------------------------------- pool membership


def test_primary_key_is_implicitly_first():
    keys = key_pool.pool_keys(ENDPOINT_ID)
    assert [k.api_key for k in keys] == [PRIMARY]
    assert keys[0].persisted is False


def test_added_keys_follow_the_primary_and_duplicates_collapse():
    key_pool.add_key(ENDPOINT_ID, SECOND, label="second")
    key_pool.add_key(ENDPOINT_ID, THIRD)
    key_pool.add_key(ENDPOINT_ID, SECOND, label="second again")  # idempotent
    keys = [k.api_key for k in key_pool.pool_keys(ENDPOINT_ID)]
    assert keys == [PRIMARY, SECOND, THIRD]


def test_same_key_can_be_pooled_on_two_endpoints():
    # The row id is scoped by endpoint: pooling one credential on two
    # endpoints must not collide on ProviderKey's primary key.
    other = "ep-pool-test-2"
    try:
        with get_db_session() as db:
            db.add(ModelEndpoint(
                id=other,
                name="Second pooled provider",
                base_url="https://api2.example.test/v1",
                api_key=PRIMARY,
                is_enabled=True,
            ))
        first = key_pool.add_key(ENDPOINT_ID, SECOND)
        second = key_pool.add_key(other, SECOND)
        assert first["id"] != second["id"]
        assert SECOND in [k.api_key for k in key_pool.pool_keys(other)]
        # Cleanup by stored id still works for the scoped rows.
        assert key_pool.remove_key(second["id"])
        assert SECOND not in [k.api_key for k in key_pool.pool_keys(other)]
    finally:
        with get_db_session() as db:
            db.query(ProviderKey).filter(ProviderKey.endpoint_id == other).delete()
            db.query(ModelEndpoint).filter(ModelEndpoint.id == other).delete()


def test_set_priority_reorders_the_pool():
    second = key_pool.add_key(ENDPOINT_ID, SECOND)
    third = key_pool.add_key(ENDPOINT_ID, THIRD)
    assert [k.api_key for k in key_pool.pool_keys(ENDPOINT_ID)] == [PRIMARY, SECOND, THIRD]

    assert key_pool.set_priority(third["id"], -5) is True
    assert [k.api_key for k in key_pool.pool_keys(ENDPOINT_ID)] == [PRIMARY, THIRD, SECOND]

    assert key_pool.set_priority("no-such-row", 1) is False
    assert second["id"] != third["id"]


def test_pooled_keys_are_encrypted_at_rest():
    from sqlalchemy import text

    key_pool.add_key(ENDPOINT_ID, SECOND, label="second")
    with get_db_session() as db:
        raw = db.execute(text("SELECT api_key FROM provider_keys")).scalar()
    assert raw.startswith("enc:") and SECOND not in raw


# --------------------------------------------------------------------------- selection


def test_selection_round_robins_by_least_recent_use():
    key_pool.add_key(ENDPOINT_ID, SECOND)
    first = key_pool.pick_key(ENDPOINT_ID)
    second = key_pool.pick_key(ENDPOINT_ID)
    assert {first, second} == {PRIMARY, SECOND}
    assert first != second


def test_cooled_key_is_skipped_and_all_cooled_falls_back():
    key_pool.add_key(ENDPOINT_ID, SECOND)
    key_pool.record_failure(ENDPOINT_ID, PRIMARY, status=429)
    assert key_pool.pick_key(ENDPOINT_ID) == SECOND
    # Everything cooling: still return something instead of failing the turn.
    key_pool.record_failure(ENDPOINT_ID, SECOND, status=429)
    assert key_pool.pick_key(ENDPOINT_ID) in {PRIMARY, SECOND}


def test_rotation_walks_the_pool_without_repeating():
    key_pool.add_key(ENDPOINT_ID, SECOND)
    key_pool.add_key(ENDPOINT_ID, THIRD)
    tried = []
    current = PRIMARY
    for _ in range(3):
        nxt = key_pool.rotate(ENDPOINT_ID, current, status=429, tried=tried)
        if nxt is None:
            break
        tried.append(current)
        current = nxt
    assert len(set(tried)) == 2 and len(tried) == 2


def test_success_clears_a_cooldown():
    key_pool.record_failure(ENDPOINT_ID, PRIMARY, status=429)
    assert key_pool.health_snapshot(ENDPOINT_ID)[key_pool.fingerprint(PRIMARY)].cooling()
    key_pool.record_success(ENDPOINT_ID, PRIMARY)
    assert not key_pool.health_snapshot(ENDPOINT_ID)[key_pool.fingerprint(PRIMARY)].cooling()


# --------------------------------------------------------------------------- headers


def test_headers_rotate_from_bearer_to_bearer(monkeypatch):
    key_pool.add_key(ENDPOINT_ID, SECOND)
    headers = {"Authorization": f"Bearer {PRIMARY}", "X-Trace": "1"}
    rotated = key_pool.rotate_headers(
        headers, "https://api.example.test/v1/chat/completions", status=429,
    )
    assert rotated is not None
    assert rotated["Authorization"] == f"Bearer {SECOND}"
    assert rotated["X-Trace"] == "1"  # unrelated headers survive
    assert headers["Authorization"] == f"Bearer {PRIMARY}"  # input untouched


def test_rotate_headers_ignores_provider_wide_failures():
    key_pool.add_key(ENDPOINT_ID, SECOND)
    headers = {"Authorization": f"Bearer {PRIMARY}"}
    assert key_pool.rotate_headers(headers, "https://api.example.test/v1", status=503) is None
    assert key_pool.rotate_headers(headers, "https://api.example.test/v1", status=429) is not None


def test_current_key_reads_both_auth_styles():
    assert key_pool.current_key({"Authorization": "Bearer abc"}) == "abc"
    assert key_pool.current_key({"x-api-key": "def"}) == "def"
    assert key_pool.current_key({}) is None


# --------------------------------------------------------------------------- endpoint integration


def test_resolve_endpoint_runtime_uses_the_pool():
    from src.endpoint_resolver import resolve_endpoint_runtime

    key_pool.add_key(ENDPOINT_ID, SECOND)
    with get_db_session() as db:
        ep = db.query(ModelEndpoint).filter(ModelEndpoint.id == ENDPOINT_ID).first()
        seen = {resolve_endpoint_runtime(ep)[1] for _ in range(4)}
    assert seen == {PRIMARY, SECOND}


def test_resolve_endpoint_runtime_survives_a_broken_pool(monkeypatch):
    from src.endpoint_resolver import resolve_endpoint_runtime

    def boom(endpoint_id):
        raise RuntimeError("no db")

    monkeypatch.setattr(key_pool, "pick_key", boom)
    with get_db_session() as db:
        ep = db.query(ModelEndpoint).filter(ModelEndpoint.id == ENDPOINT_ID).first()
        base, key = resolve_endpoint_runtime(ep)
    assert key == PRIMARY and base.startswith("https://api.example.test")


def test_describe_pool_is_browser_safe():
    key_pool.add_key(ENDPOINT_ID, SECOND, label="backup")
    key_pool.record_failure(ENDPOINT_ID, PRIMARY, status=429)
    described = key_pool.describe_pool(ENDPOINT_ID)
    blob = json.dumps(described)
    assert SECOND not in blob and PRIMARY not in blob
    assert described["key_count"] == 2 and described["rotation_ready"] is True
    assert described["healthy_count"] == 1
    assert [k["masked"] for k in described["keys"]][1] == key_pool.mask_key(SECOND)


# --------------------------------------------------------------------------- streaming hook


def test_stream_error_payload_parses_status():
    from src.llm_core import _stream_error_payload

    chunk = 'event: error\ndata: {"error": "rate limited", "status": 429}\n\n'
    assert _stream_error_payload(chunk) == (429, "rate limited")
    assert _stream_error_payload('data: {"delta": "hi"}\n\n') == (None, "")


def test_stream_retries_on_a_fresh_key_before_any_output(monkeypatch):
    """429 before the first token must be invisible to the user."""
    from src import llm_core

    key_pool.add_key(ENDPOINT_ID, SECOND)
    calls = []

    async def fake_inner(url, model, messages, **kwargs):
        calls.append(kwargs.get("headers", {}).get("Authorization"))
        if len(calls) == 1:
            yield 'event: error\ndata: {"error": "quota", "status": 429}\n\n'
            return
        yield 'data: {"delta": "hello"}\n\n'
        yield "data: [DONE]\n\n"

    monkeypatch.setattr(llm_core, "_stream_llm_inner", fake_inner)
    monkeypatch.setattr(llm_core, "_stream_target_url", lambda url: url)

    async def run():
        chunks = []
        async for chunk in llm_core.stream_llm(
            "https://api.example.test/v1",
            "model-x",
            [{"role": "user", "content": "hi"}],
            headers={"Authorization": f"Bearer {PRIMARY}"},
        ):
            chunks.append(chunk)
        return chunks

    chunks = asyncio.run(run())
    assert calls == [f"Bearer {PRIMARY}", f"Bearer {SECOND}"]
    assert any('"delta": "hello"' in c for c in chunks)
    assert not any(c.startswith("event: error") for c in chunks)


def test_stream_continues_mid_answer_on_the_next_key(monkeypatch):
    """A key that dies mid-sentence hands the partial text to the next key."""
    from src import llm_core

    key_pool.add_key(ENDPOINT_ID, SECOND)
    calls = []

    async def fake_inner(url, model, messages, **kwargs):
        calls.append(messages)
        if len(calls) == 1:
            yield 'data: {"delta": "The answer is par"}\n\n'
            yield 'event: error\ndata: {"error": "quota", "status": 429}\n\n'
            return
        yield 'data: {"delta": "tially done."}\n\n'
        yield "data: [DONE]\n\n"

    monkeypatch.setattr(llm_core, "_stream_llm_inner", fake_inner)
    monkeypatch.setattr(llm_core, "_stream_target_url", lambda url: url)

    async def run():
        return [c async for c in llm_core.stream_llm(
            "https://api.example.test/v1", "model-x",
            [{"role": "user", "content": "hi"}],
            headers={"Authorization": f"Bearer {PRIMARY}"},
        )]

    chunks = asyncio.run(run())
    assert len(calls) == 2
    # The retry carries the partial answer as an assistant prefix.
    assert calls[1][-1]["role"] == "assistant"
    assert calls[1][-1]["content"] == "The answer is par"
    # Nothing is repeated to the user, and nothing errors out.
    assert not any(c.startswith("event: error") for c in chunks)
    text = "".join(llm_core._stream_delta_text(c) for c in chunks)
    assert text == "The answer is partially done."


def test_stream_surfaces_the_error_when_no_key_is_left(monkeypatch):
    """A single-key endpoint keeps the old behaviour: the error is visible."""
    from src import llm_core

    calls = []

    async def fake_inner(url, model, messages, **kwargs):
        calls.append(1)
        yield 'data: {"delta": "partial"}\n\n'
        yield 'event: error\ndata: {"error": "rate limited", "status": 429}\n\n'

    monkeypatch.setattr(llm_core, "_stream_llm_inner", fake_inner)
    monkeypatch.setattr(llm_core, "_stream_target_url", lambda url: url)

    async def run():
        return [c async for c in llm_core.stream_llm(
            "https://api.example.test/v1", "model-x",
            [{"role": "user", "content": "hi"}],
            headers={"Authorization": f"Bearer {PRIMARY}"},
        )]

    chunks = asyncio.run(run())
    assert len(calls) == 1
    assert any(c.startswith("event: error") for c in chunks)


def test_stream_does_not_resume_after_tool_calls(monkeypatch):
    """Tool-call streams restart cleanly or fail; they are never spliced."""
    from src import llm_core

    key_pool.add_key(ENDPOINT_ID, SECOND)
    calls = []

    async def fake_inner(url, model, messages, **kwargs):
        calls.append(messages)
        yield 'data: {"type": "tool_calls", "calls": [{"name": "read"}]}\n\n'
        yield 'event: error\ndata: {"error": "rate limited", "status": 429}\n\n'

    monkeypatch.setattr(llm_core, "_stream_llm_inner", fake_inner)
    monkeypatch.setattr(llm_core, "_stream_target_url", lambda url: url)

    async def run():
        return [c async for c in llm_core.stream_llm(
            "https://api.example.test/v1", "model-x",
            [{"role": "user", "content": "hi"}],
            headers={"Authorization": f"Bearer {PRIMARY}"},
        )]

    chunks = asyncio.run(run())
    assert len(calls) == 1
    assert any(c.startswith("event: error") for c in chunks)


# --------------------------------------------------------------------------- non-stream hook


class _FakeResponse:
    def __init__(self, status_code, payload=None, text="", headers=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or json.dumps(self._payload)
        self.headers = headers or {}
        self.is_success = 200 <= status_code < 300
        self.content = self.text.encode()

    def json(self):
        return self._payload


def test_non_stream_call_retries_on_the_next_key(monkeypatch):
    """Background callers (research, tasks, skills) must rotate too."""
    from src import llm_core

    key_pool.add_key(ENDPOINT_ID, SECOND)
    seen_auth = []
    responses = [
        _FakeResponse(429, text='{"error": "rate limited"}', headers={"retry-after": "9"}),
        _FakeResponse(200, {"model": "model-x", "choices": [{"message": {"content": "done"}}]}),
    ]

    async def fake_post(client, url, headers, **kwargs):
        seen_auth.append((headers or {}).get("Authorization"))
        return responses.pop(0)

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware_async", fake_post)
    monkeypatch.setattr(llm_core, "_get_http_client", lambda: object())

    async def run():
        return await llm_core.llm_call_async(
            "https://api.example.test/v1", "model-x",
            [{"role": "user", "content": "hi"}],
            headers={"Authorization": f"Bearer {PRIMARY}"},
        )

    assert asyncio.run(run()) == "done"
    assert seen_auth == [f"Bearer {PRIMARY}", f"Bearer {SECOND}"]
    # The failed key is resting, the working key is recorded as a success.
    health = key_pool.health_snapshot(ENDPOINT_ID)
    assert health[key_pool.fingerprint(PRIMARY)].cooling()
    assert health[key_pool.fingerprint(SECOND)].successes == 1


def test_non_stream_call_keeps_the_error_when_no_key_is_left(monkeypatch):
    from src import llm_core

    async def fake_post(client, url, headers, **kwargs):
        return _FakeResponse(429, text='{"error": "rate limited"}')

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware_async", fake_post)
    monkeypatch.setattr(llm_core, "_get_http_client", lambda: object())

    async def run():
        try:
            # A distinct model keeps llm_call_async's response cache out of the way.
            await llm_core.llm_call_async(
                "https://api.example.test/v1", "model-no-pool",
                [{"role": "user", "content": "different prompt"}],
                headers={"Authorization": f"Bearer {PRIMARY}"},
            )
        except Exception as exc:  # noqa: BLE001 - the status is the assertion
            return exc
        return None

    error = asyncio.run(run())
    assert error is not None and getattr(error, "status_code", None) == 429


def test_200_with_an_error_body_counts_as_a_key_failure(monkeypatch):
    """Some providers answer 200 + {"error": ...}; that key is not healthy."""
    from src import llm_core

    async def fake_post(client, url, headers, **kwargs):
        return _FakeResponse(200, {"error": {"message": "quota exhausted", "type": "insufficient_quota"}})

    monkeypatch.setattr(llm_core, "httpx_post_kimi_aware_async", fake_post)
    monkeypatch.setattr(llm_core, "_get_http_client", lambda: object())

    async def run():
        try:
            await llm_core.llm_call_async(
                "https://api.example.test/v1", "model-200-error",
                [{"role": "user", "content": "200 with error"}],
                headers={"Authorization": f"Bearer {PRIMARY}"},
                max_retries=1,
            )
        except Exception as exc:  # noqa: BLE001
            return exc
        return None

    assert asyncio.run(run()) is not None
    health = key_pool.health_snapshot(ENDPOINT_ID)
    entry = health.get(key_pool.fingerprint(PRIMARY))
    assert entry is not None
    assert entry.successes == 0        # never counted as a success
    assert entry.failures >= 1


def test_a_removed_primary_key_is_not_served_from_the_cache():
    """Rotation may cache pooled keys; a replaced/removed primary must not be."""
    from src.endpoint_resolver import resolve_endpoint_runtime

    key_pool.add_key(ENDPOINT_ID, SECOND)
    with get_db_session() as db:
        ep = db.query(ModelEndpoint).filter(ModelEndpoint.id == ENDPOINT_ID).first()
        assert resolve_endpoint_runtime(ep)[1] in {PRIMARY, SECOND}
    # Rotation just cached the pool; now the primary is revoked.
    with get_db_session() as db:
        row = db.query(ModelEndpoint).filter(ModelEndpoint.id == ENDPOINT_ID).first()
        row.api_key = None
        db.flush()
    with get_db_session() as db:
        ep = db.query(ModelEndpoint).filter(ModelEndpoint.id == ENDPOINT_ID).first()
        for _ in range(3):
            assert resolve_endpoint_runtime(ep)[1] == SECOND


# --------------------------------------------------------------------------- endpoint lookup (B12)

def test_endpoint_for_key_resolves_primary_key():
    assert key_pool.endpoint_for_key(PRIMARY) == ENDPOINT_ID


def test_endpoint_for_key_resolves_pool_key():
    key_pool.add_key(ENDPOINT_ID, SECOND)
    assert key_pool.endpoint_for_key(SECOND) == ENDPOINT_ID


def test_endpoint_for_key_unknown_and_empty():
    assert key_pool.endpoint_for_key("sk-never-registered-9999") is None
    assert key_pool.endpoint_for_key("") is None
    assert key_pool.endpoint_for_key(None) is None


def test_endpoint_for_key_caches_primary_fingerprints(monkeypatch):
    real_fingerprint = key_pool.fingerprint
    calls = []

    def counting(value):
        calls.append(value)
        return real_fingerprint(value)

    monkeypatch.setattr(key_pool, "fingerprint", counting)
    assert key_pool.endpoint_for_key(PRIMARY) == ENDPOINT_ID
    first_calls = len(calls)
    calls.clear()
    assert key_pool.endpoint_for_key(PRIMARY) == ENDPOINT_ID
    # The endpoint row is served from the ciphertext-keyed fingerprint cache:
    # only the queried key itself is fingerprinted on the repeat lookup.
    assert len(calls) == 1
    assert first_calls > 1


def test_endpoint_for_key_sees_primary_key_rotation():
    rotated = "sk-rotated-7777"
    assert key_pool.endpoint_for_key(PRIMARY) == ENDPOINT_ID
    with get_db_session() as db:
        row = db.query(ModelEndpoint).filter(ModelEndpoint.id == ENDPOINT_ID).first()
        row.api_key = rotated
    assert key_pool.endpoint_for_key(rotated) == ENDPOINT_ID
    assert key_pool.endpoint_for_key(PRIMARY) is None


def test_endpoint_for_key_prunes_deleted_endpoint():
    other_id = "ep-lookup-other"
    try:
        with get_db_session() as db:
            db.add(ModelEndpoint(
                id=other_id,
                name="Second endpoint",
                base_url="https://api.example.test/v2",
                api_key="sk-other-5555",
                is_enabled=True,
            ))
        assert key_pool.endpoint_for_key("sk-other-5555") == other_id
        with get_db_session() as db:
            db.query(ModelEndpoint).filter(ModelEndpoint.id == other_id).delete()
        assert key_pool.endpoint_for_key("sk-other-5555") is None
        assert other_id not in key_pool._ENDPOINT_KEY_FP_CACHE
    finally:
        with get_db_session() as db:
            db.query(ModelEndpoint).filter(ModelEndpoint.id == other_id).delete()
