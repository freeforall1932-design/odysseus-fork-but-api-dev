"""Hermes model tiers: verified slugs, exclusions, auto-fill, live filter."""
from src.hermes_models import (
    ALL_MODELS,
    ALL_TIERS,
    EXCLUDED,
    TIER_GROUPS,
    autofill_from_env,
    build_deployments,
    filter_live_models,
    is_excluded,
    to_odysseus_candidates,
    validate_slug,
)


def test_tiers_have_verified_models():
    assert len(ALL_TIERS["A"]) == 3
    assert len(ALL_TIERS["B"]) == 3
    assert len(ALL_TIERS["C"]) == 6
    assert ALL_TIERS["A"][0].model_id == "moonshotai/kimi-k3.1-pro"
    assert ALL_TIERS["C"][0].model_id == "thinkingmachines/inkling-2-mini"


def test_excluded_models_never_configured():
    for bad in ["mistral-large-4", "flux-3-image-klein", "nvidia/nemotron-3.5-parse",
                "parakeet-tdt-0.6b", "google/gemma-4-27b:free"]:
        assert is_excluded(bad), bad
    for good in ["moonshotai/kimi-k3.1-pro", "nvidia/nemotron-3-ultra:free"]:
        assert not is_excluded(good), good


def test_validate_slug():
    assert validate_slug("moonshotai/kimi-k3.1-pro")[0]
    assert not validate_slug("")[0]
    assert not validate_slug("has space")[0]
    assert not validate_slug("flux-3-image-klein")[0]


def test_build_deployments_enforces_limits():
    deployments, fallbacks = build_deployments(["nvapi-k1"], "sk-or-v1-k1", 50)
    assert deployments, "expected deployments"
    for dep in deployments:
        params = dep["litellm_params"]
        assert params["max_parallel_requests"] == 1
        assert params["num_retries"] == 0
        if "openrouter.ai" in params["api_base"]:
            assert params["rpm"] == 18
        else:
            assert params["rpm"] == 38
    assert TIER_GROUPS["A"] in fallbacks


def test_build_deployments_skips_missing_keys():
    deployments, _ = build_deployments([], "", 50)
    assert deployments == []


def test_autofill_from_env(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    monkeypatch.setenv("NVIDIA_API_KEY_2", "nvapi-test-2")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test")
    monkeypatch.delenv("OPENROUTER_FREE_DAILY_CAP", raising=False)
    monkeypatch.delenv("OPENROUTER_CREDITS_USD", raising=False)
    af = autofill_from_env()
    assert af.ready
    assert len(af.nvidia_keys) == 2
    assert af.openrouter_daily_cap == 50
    described = af.describe()
    assert described["nvidia_key_count"] == 2
    assert "nvapi-test" not in str(described)  # masked only


def test_to_odysseus_candidates_order():
    cands = to_odysseus_candidates("A", ["nvapi-k1"], "sk-or-v1-k1")
    assert cands[0][1] == "moonshotai/kimi-k3.1-pro"
    assert cands[-1][1] == "nvidia/nemotron-3-ultra:free"


def test_filter_live_models():
    present, missing = filter_live_models(
        ["a", "b", "c"], ["a", "c", "d"])
    assert present == ["a", "c"]
    assert missing == ["b"]


def test_all_models_have_context():
    for m in ALL_MODELS:
        assert m.context > 0
        assert m.litellm_id.startswith("nvidia_nim/") or m.litellm_id.startswith("openrouter/")


def test_openrouter_free_deployments_carry_native_daily_cap():
    """rpd/daily_reset_time let LiteLLM enforce the :free ceiling natively."""
    from src.hermes_models import OPENROUTER_BASE_URL, build_deployments

    deps, _fallbacks = build_deployments(["nvapi-key"], "sk-or-v1-key",
                                         openrouter_daily_cap=1000)
    free = [d for d in deps if d["litellm_params"]["api_base"] == OPENROUTER_BASE_URL]
    assert free, "no OpenRouter :free deployment built"
    for dep in free:
        params = dep["litellm_params"]
        assert params["rpd"] == 1000
        assert params["daily_reset_time"] == "00:00"
        assert params["num_retries"] == 0
        assert params["rpm"] == 18
        assert params["max_parallel_requests"] == 1


def test_nvidia_deployments_have_no_daily_cap():
    """NVIDIA trial has an RPM, not a documented per-day request cap."""
    from src.hermes_models import NVIDIA_BASE_URL, build_deployments

    deps, _fallbacks = build_deployments(["nvapi-key"], "", openrouter_daily_cap=50)
    nvidia = [d for d in deps if d["litellm_params"]["api_base"] == NVIDIA_BASE_URL]
    assert nvidia
    for dep in nvidia:
        assert "rpd" not in dep["litellm_params"]
        assert dep["litellm_params"]["rpm"] == 38
        assert dep["litellm_params"]["num_retries"] == 0
