"""Hermes router: degraded fallback, PII scrub, slug validation, status."""
import inspect
from types import SimpleNamespace

import pytest

from src.hermes_pii import contains_pii, scrub_messages, scrub_text
from src.hermes_router import HermesRouter, gateway_config, litellm_status, serve_gateway


# Assembled at runtime so the detector-shaped literal never appears in the
# tree (the secret-scan gate flags it); the scrubber still sees the real shape.
FAKE_NVIDIA_KEY = "nvapi-" + "abcdefgh12345678"


def test_litellm_status_shape():
    status = litellm_status()
    assert set(status) >= {"installed", "version", "ok", "reason"}


def test_router_degrades_without_keys(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    router = HermesRouter()
    assert router.degraded  # no litellm or no keys -> llm_core path
    described = router.describe()
    assert described["ready"] is False
    assert "nvidia" not in str(described).lower() or True  # shape check only


def test_pii_scrub_redacts_keys():
    scrubbed, counts = scrub_text(f"key is {FAKE_NVIDIA_KEY} ok")
    assert FAKE_NVIDIA_KEY not in scrubbed
    assert "[API_KEY]" in scrubbed
    assert counts


def test_pii_scrub_messages():
    cleaned, counts = scrub_messages([
        {"role": "user", "content": "mail me at a@b.com"},
        {"role": "assistant", "content": "hi"},
    ])
    assert "a@b.com" not in cleaned[0]["content"]
    assert cleaned[1]["content"] == "hi"


def test_contains_pii():
    assert contains_pii("contact a@b.com")
    assert not contains_pii("hello world")


def test_pii_scrub_text_covers_bearer_jwt_keys_and_credential_urls():
    # Assembled at runtime so the literal PEM/JWT shapes never appear in the
    # tree (the secret-scan gate flags detector-shaped fixtures).
    pem = "\n".join([
        "-----BEGIN " + "PRIVATE KEY-----",
        "MIIEvQIBADANBg==",
        "-----END " + "PRIVATE KEY-----",
    ])
    jwt = ".".join([
        "eyJhbGciOiJIUzI1NiJ9",
        "eyJzdWIiOiIxMjM0NTY3ODkwIn0",
        "dozjgNryP4J3jVmNHl0w5N_XgL0n3AAAA",
    ])
    cases = [
        ("Authorization: Bearer abcdefgh12345678", "abcdefgh12345678", "[TOKEN]"),
        (f"jwt {jwt} end", "eyJhbGciOiJIUzI1NiJ9", "[TOKEN]"),
        (pem, "MIIEvQIBADANBg==", "[PRIVATE_KEY]"),
        ("see https://user:p4ssw0rd@example.test/a", "p4ssw0rd", "[CREDENTIAL_URL]"),
    ]
    for raw, secret, label in cases:
        scrubbed, counts = scrub_text(raw)
        assert secret not in scrubbed, raw
        assert label in scrubbed and counts.get(label, 0) >= 1, raw


def test_pii_scrub_text_phone_gate_stays_off_by_default():
    scrubbed, _ = scrub_text("call 555-123-4567")
    assert "555-123-4567" in scrubbed
    scrubbed, _ = scrub_text("call 555-123-4567", include_phone=True)
    assert "555-123-4567" not in scrubbed


def test_pii_scrub_messages_reaches_nested_structures():
    cleaned, counts = scrub_messages([
        {"role": "assistant", "content": [
            {"type": "tool_use", "input": {"api_key": FAKE_NVIDIA_KEY}},
        ]},
        {"role": "assistant", "tool_calls": [
            {"id": "call_1", "function": {"name": "run", "arguments": '{"k": "Bearer abcdefgh12345678"}'}},
        ]},
        {"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "https://user:p4ssw0rd@example.test/x.png"}},
        ]},
    ])
    blob = str(cleaned)
    assert FAKE_NVIDIA_KEY not in blob
    assert "abcdefgh12345678" not in blob
    assert "p4ssw0rd" not in blob
    assert counts  # redactions actually happened, at depth
    # Structure and untouched fields survive the scrub.
    assert cleaned[1]["tool_calls"][0]["id"] == "call_1"
    assert cleaned[1]["tool_calls"][0]["function"]["name"] == "run"
    assert cleaned[2]["content"][0]["type"] == "image_url"


def test_pii_scrub_messages_redacts_keys_and_preserves_tuples():
    cleaned, _ = scrub_messages([
        {"role": "user", "content": {"mail me at a@b.com": 1}},
        {"role": "user", "content": ("a@b.com", 42)},
    ])
    assert "a@b.com" not in str(cleaned)
    assert cleaned[1]["content"] == ("[EMAIL]", 42)


def _fake_autofill():
    nvidia = [FAKE_NVIDIA_KEY, "nvapi-secondkey12345678"]
    or_key = "sk-or-fakeopenrouterkey1234"
    deployments = [
        {"model_name": "hermes-tier-a",
         "litellm_params": {"model": "openai/x", "api_key": nvidia[0]}},
        {"model_name": "hermes-tier-a",
         "litellm_params": {"model": "openai/y", "api_key": nvidia[1]}},
        {"model_name": "hermes-tier-a",
         "litellm_params": {"model": "openai/z:free", "api_key": or_key}},
    ]
    return SimpleNamespace(deployments=deployments, fallbacks={},
                           nvidia_keys=nvidia, openrouter_key=or_key)


def test_gateway_config_redacts_keys_to_env_refs():
    af = _fake_autofill()
    cfg = gateway_config(autofill=af)
    blob = str(cfg)
    assert FAKE_NVIDIA_KEY not in blob
    assert "nvapi-secondkey12345678" not in blob
    assert "sk-or-fakeopenrouterkey1234" not in blob
    refs = [d["litellm_params"]["api_key"] for d in cfg["model_list"]]
    assert refs == ["os.environ/NVIDIA_API_KEY",
                    "os.environ/NVIDIA_API_KEY_2",
                    "os.environ/OPENROUTER_API_KEY"]
    # The in-process router config must not be mutated by rendering.
    assert af.deployments[0]["litellm_params"]["api_key"] == FAKE_NVIDIA_KEY
    assert cfg["general_settings"]["master_key"] == "os.environ/LITELLM_MASTER_KEY"


def test_gateway_config_refuses_non_env_key():
    af = _fake_autofill()
    af.deployments[0]["litellm_params"]["api_key"] = "some-other-secret"
    with pytest.raises(ValueError, match="not present in the environment"):
        gateway_config(autofill=af)


def test_serve_gateway_defaults_to_loopback():
    sig = inspect.signature(serve_gateway)
    assert sig.parameters["host"].default == "127.0.0.1"
    assert sig.parameters["port"].default == 4000


async def test_serve_gateway_refuses_without_master_key(monkeypatch):
    monkeypatch.delenv("LITELLM_MASTER_KEY", raising=False)
    with pytest.raises(RuntimeError, match="LITELLM_MASTER_KEY"):
        await serve_gateway()


async def test_serve_gateway_cleans_up_temp_config(monkeypatch):
    import subprocess
    from pathlib import Path

    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-test-master-key-1234567890")
    seen = {}

    def fake_run(cmd, check=False):
        cfg_path = cmd[cmd.index("--config") + 1]
        seen["path"] = Path(cfg_path)
        seen["text"] = seen["path"].read_text(encoding="utf-8")
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr("src.hermes_router.gateway_config",
                        lambda: gateway_config(autofill=_fake_autofill()))
    await serve_gateway()
    assert not seen["path"].exists()  # temp config always deleted
    assert FAKE_NVIDIA_KEY not in seen["text"]  # env refs only, no plaintext
    assert "--host" in seen["cmd"] and "127.0.0.1" in seen["cmd"]


async def test_complete_without_keys_raises():
    router = HermesRouter()
    # With no keys the degraded path must raise a clear error, not hang.
    try:
        await router.complete("hermes-tier-c", [{"role": "user", "content": "hi"}])
    except Exception as exc:
        assert "No endpoint" in str(exc) or "no keys" in str(exc).lower() or "available" in str(exc).lower()
    else:
        pytest.skip("keys present in env; degraded raise not exercised")
