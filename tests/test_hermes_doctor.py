"""Track E6 — `scripts/hermes_doctor.py` (the first run on a fresh install)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "hermes_doctor.py"


def _load():
    spec = importlib.util.spec_from_file_location("hermes_doctor", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _clear_keys(monkeypatch):
    for name in ["NVIDIA_API_KEY", "OPENROUTER_API_KEY"] + [f"NVIDIA_API_KEY_{i}" for i in range(2, 21)]:
        monkeypatch.delenv(name, raising=False)


def test_script_is_runnable_and_emits_json():
    import os

    env = {"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--offline", "--json"],
        capture_output=True, text=True, cwd=str(ROOT), env=env, timeout=60,
    )
    data = json.loads(proc.stdout)
    assert "checks" in data and "next" in data and "ok" in data
    labels = [c["label"] for c in data["checks"]]
    assert labels == ["Python", "API keys", "litellm", "pacing", "NIM slugs", "environment"]
    # Without keys it must fail closed (exit 1) and print a next command.
    assert proc.returncode == 1
    assert "NVIDIA_API_KEY" in data["next"]


def test_keys_are_masked_and_never_echoed(monkeypatch):
    doc = _load()
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-SECRETVALUE123456")
    monkeypatch.setenv("NVIDIA_API_KEY_2", "nvapi-SECONDVALUE999")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-SECRETVALUE000")
    check = doc._keys_check()
    assert check["status"] == "ok"
    assert "SECRETVALUE" not in json.dumps(check)
    assert "…" in check["keys"]["nvidia"][0]
    assert "2 NVIDIA key(s)" in check["detail"]


def test_missing_keys_are_a_failure(monkeypatch):
    doc = _load()
    _clear_keys(monkeypatch)
    check = doc._keys_check()
    assert check["status"] == "fail"


def test_litellm_below_the_floor_is_a_failure(monkeypatch):
    doc = _load()
    import src.hermes_pacer as pacer

    monkeypatch.setattr(pacer, "litellm_version_ok", lambda v: False)
    # Hermetic: do not assume a real litellm install in this environment
    # (without one the check short-circuits to WARN before the floor test).
    monkeypatch.setattr("importlib.metadata.version", lambda name: "1.0.0")
    check = doc._litellm_check()
    assert check["status"] == "fail"
    assert "security pin" in check["detail"]


def test_pacing_off_is_a_warning(monkeypatch):
    doc = _load()
    monkeypatch.setenv("ODYSSEUS_LLM_PACING", "0")
    check = doc._pacing_check()
    assert check["status"] == "warn"
    assert "OFF" in check["detail"]
    monkeypatch.setenv("ODYSSEUS_LLM_PACING", "1")
    check = doc._pacing_check()
    assert check["status"] == "ok"
    assert "18 rpm" in check["detail"] and "38 rpm" in check["detail"]


def test_python_version_gates(monkeypatch):
    doc = _load()
    monkeypatch.setattr(doc.platform, "python_version", lambda: "3.10.9")
    assert doc._python_check()["status"] == "fail"
    monkeypatch.setattr(doc.platform, "python_version", lambda: "3.11.2")
    assert doc._python_check()["status"] == "warn"
    monkeypatch.setattr(doc.platform, "python_version", lambda: "3.11.5")
    assert doc._python_check()["status"] == "ok"


def test_collect_picks_a_next_command_for_no_keys(monkeypatch):
    doc = _load()
    _clear_keys(monkeypatch)
    monkeypatch.setattr(doc, "_load_dotenv", lambda: None)
    result = doc.collect(offline=True)
    assert result["ok"] is False
    assert "NVIDIA_API_KEY" in result["next"]
    # Render never leaks key material and always ends with a Next line.
    text = doc.render(result)
    assert "[FAIL] API keys" in text and text.rstrip().splitlines()[-1].startswith("Next:")
