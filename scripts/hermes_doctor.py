#!/usr/bin/env python3
"""Hermes doctor — the first thing to run on a fresh install (Track E6).

Prints, in order, only what decides whether the Hermes harness can run:

1. Python version + the safe pairing note (litellm needs >= 3.11 or 3.12;
   the ``soupsieve>=4.0.0`` floor needs >= 3.11.5).
2. Which Hermes keys exist in ``.env`` / the environment, masked (never a
   full key), and how many NVIDIA keys (round-robin pool).
3. The litellm version versus the security floor (``>= 1.100.4``), and
   whether the harness will use the in-process Router or fall back to
   ``llm_core``.
4. The pacer settings the app will actually use (rpm / min-interval /
   daily cap) for each paced host, and whether pacing is on.
5. The NIM slug check against the live ``/v1/models`` list when a key is
   present (network failure is a warning, not an error).
6. Virtual-environment health: the interpreter, whether ``requirements.txt``
   essentials import, and whether an app ``.env`` is present.
7. One exact next command, chosen from what failed (or "ready").

Usage::

    python scripts/hermes_doctor.py
    python scripts/hermes_doctor.py --offline     # skip the live NIM check
    python scripts/hermes_doctor.py --json        # machine-readable result

Exit code is 0 when nothing is blocking (warnings are fine), 1 when a
blocking problem was found. Never prints key material.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OK = "ok"
WARN = "warn"
FAIL = "fail"


def _mask(value: str) -> str:
    """Never return a usable key: first 6 and last 4 only."""
    text = (value or "").strip()
    if not text:
        return "(missing)"
    if len(text) <= 10:
        return text[0] + "…"
    return f"{text[:6]}…{text[-4:]}"


def _env_file_present() -> bool:
    return (ROOT / ".env").is_file()


def _load_dotenv() -> None:
    """Read ``.env`` like the app does (utf-8-sig for Windows Notepad)."""
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env", encoding="utf-8-sig", override=False)
    except Exception:
        # Fall back to a tiny parser so the doctor works before deps install.
        env_path = ROOT / ".env"
        if not env_path.is_file():
            return
        try:
            for line in env_path.read_text(encoding="utf-8-sig").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, _, value = line.partition("=")
                name = name.strip()
                if name and name not in os.environ:
                    os.environ[name] = value.strip().strip('"').strip("'")
        except OSError:
            pass


def _nvidia_keys() -> List[str]:
    keys: List[str] = []
    first = (os.environ.get("NVIDIA_API_KEY") or "").strip()
    if first:
        keys.append(first)
    for i in range(2, 21):
        key = (os.environ.get(f"NVIDIA_API_KEY_{i}") or "").strip()
        if key:
            keys.append(key)
    return keys


def _python_check() -> Dict[str, Any]:
    version = platform.python_version()
    parts = tuple(int(x) for x in version.split(".")[:3] if x.isdigit())
    status = OK
    detail = version
    if parts < (3, 11, 0):
        status = FAIL
        detail = f"{version} — litellm and the app need Python >= 3.11"
    elif parts < (3, 11, 5):
        status = WARN
        detail = (f"{version} — safe for litellm, but below 3.11.5: "
                  "soupsieve>=4.0.0 (the Soup Sieve advisory floor) needs >= 3.11.5")
    return {"status": status, "label": "Python", "detail": detail}


def _keys_check() -> Dict[str, Any]:
    nv = _nvidia_keys()
    or_key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if not nv and not or_key:
        return {
            "status": FAIL,
            "label": "API keys",
            "detail": "No NVIDIA_API_KEY or OPENROUTER_API_KEY in .env",
            "keys": {"nvidia": [], "openrouter": ""},
        }
    bits: List[str] = []
    for i, key in enumerate(nv[:4], start=1):
        bits.append(f"NVIDIA_API_KEY{'' if i == 1 else f'_{i}'}={_mask(key)}")
    if len(nv) > 4:
        bits.append(f"+{len(nv) - 4} more NVIDIA key(s)")
    if or_key:
        bits.append(f"OPENROUTER_API_KEY={_mask(or_key)}")
    return {
        "status": OK,
        "label": "API keys",
        "detail": f"{len(nv)} NVIDIA key(s), OpenRouter {'yes' if or_key else 'no'} — "
                  + ", ".join(bits),
        "keys": {"nvidia": [_mask(k) for k in nv], "openrouter": _mask(or_key) if or_key else ""},
    }


def _litellm_check() -> Dict[str, Any]:
    try:
        from src.hermes_pacer import LITELLM_MIN_SAFE_VERSION, litellm_version_ok
    except Exception as exc:  # pragma: no cover - import failure is itself a finding
        return {"status": FAIL, "label": "litellm", "detail": f"cannot import Hermes modules: {exc}"}
    try:
        from importlib.metadata import version as dist_version

        installed = dist_version("litellm")
    except Exception:
        installed = None
    if installed is None:
        return {
            "status": WARN,
            "label": "litellm",
            "detail": "not installed — the harness falls back to llm_core (slower, no tiers)",
        }
    if litellm_version_ok(installed):
        return {"status": OK, "label": "litellm",
                "detail": f"{installed} (>= {LITELLM_MIN_SAFE_VERSION}, in-process Router)"}
    return {
        "status": FAIL,
        "label": "litellm",
        "detail": f"{installed} is below the security pin {LITELLM_MIN_SAFE_VERSION} or is a "
                  "compromised build (1.82.7 / 1.82.8) — upgrade before using the harness",
    }


def _pacing_check() -> Dict[str, Any]:
    try:
        from src import llm_pacing
    except Exception as exc:  # pragma: no cover
        return {"status": WARN, "label": "pacing", "detail": f"cannot import llm_pacing: {exc}"}
    if not llm_pacing.pacing_enabled():
        return {"status": WARN, "label": "pacing",
                "detail": "ODYSSEUS_LLM_PACING=0 — pacing is OFF, bursts may 429"}
    rows: List[str] = []
    for host, _factory in llm_pacing._PACED_HOSTS:
        cfg = llm_pacing.pacer_config_for(f"https://{host}/v1")
        if cfg is None:
            continue
        cap = f", daily cap {cfg.daily_cap}" if cfg.daily_cap else ""
        rows.append(f"{host}: {cfg.rpm} rpm, {cfg.min_interval:.2f}s between calls{cap}")
    return {"status": OK, "label": "pacing",
            "detail": "; ".join(rows) or "no paced hosts configured"}


def _nim_slug_check(offline: bool) -> Dict[str, Any]:
    keys = _nvidia_keys()
    if not keys:
        return {"status": WARN, "label": "NIM slugs",
                "detail": "skipped — no NVIDIA_API_KEY"}
    if offline:
        return {"status": WARN, "label": "NIM slugs", "detail": "skipped (--offline)"}
    try:
        from src.hermes_models import ALL_MODELS, filter_live_models
        import httpx

        wanted = [m.model_id for m in ALL_MODELS if m.provider == "nvidia"]
        resp = httpx.get(
            "https://integrate.api.nvidia.com/v1/models",
            headers={"Authorization": f"Bearer {keys[0]}"},
            timeout=10.0,
        )
        if resp.status_code != 200:
            return {"status": WARN, "label": "NIM slugs",
                    "detail": f"live check returned HTTP {resp.status_code}; skipped"}
        live = [m.get("id", "") for m in (resp.json().get("data") or []) if isinstance(m, dict)]
        _ok, missing = filter_live_models(wanted, live)
        if missing:
            return {"status": WARN, "label": "NIM slugs",
                    "detail": f"{len(missing)} configured slug(s) not in /v1/models: {', '.join(missing[:5])}"}
        return {"status": OK, "label": "NIM slugs",
                "detail": f"all {len(wanted)} configured NVIDIA slugs are live"}
    except Exception as exc:
        return {"status": WARN, "label": "NIM slugs",
                "detail": f"live check unavailable ({type(exc).__name__}); skipped"}


def _venv_check() -> Dict[str, Any]:
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    missing: List[str] = []
    for module in ("fastapi", "uvicorn", "httpx", "pydantic", "sqlalchemy", "dotenv"):
        try:
            __import__(module)
        except Exception:
            missing.append(module)
    parts: List[str] = [f"interpreter {sys.executable}"]
    if not in_venv:
        parts.append("not a virtualenv")
    parts.append(".env present" if _env_file_present() else ".env MISSING (copy .env.example)")
    status = OK
    if missing:
        status = FAIL
        parts.append(f"missing imports: {', '.join(missing)}")
    elif not in_venv:
        status = WARN
    return {"status": status, "label": "environment", "detail": "; ".join(parts)}


def collect(offline: bool = False) -> Dict[str, Any]:
    _load_dotenv()
    checks = [
        _python_check(),
        _keys_check(),
        _litellm_check(),
        _pacing_check(),
        _nim_slug_check(offline),
        _venv_check(),
    ]
    failures = [c for c in checks if c["status"] == FAIL]
    if not any(c["label"] == "API keys" and c["status"] == OK for c in checks):
        next_command = ("Open .env (or copy .env.example to .env) and add NVIDIA_API_KEY "
                        "and/or OPENROUTER_API_KEY, then run: python scripts/hermes_doctor.py")
    elif failures:
        next_command = "Fix the FAIL lines above, then run: python scripts/hermes_doctor.py"
    else:
        next_command = ("Ready: start the app (python app.py) and open Providers -> Hermes, "
                        "or run: python verify_harness.py")
    return {"checks": checks, "ok": not failures, "next": next_command}


def render(result: Dict[str, Any]) -> str:
    mark = {OK: "OK  ", WARN: "WARN", FAIL: "FAIL"}
    lines = ["Hermes doctor", "=" * 13]
    for c in result["checks"]:
        lines.append(f"[{mark.get(c['status'], '??  ')}] {c['label']}: {c['detail']}")
    lines.append("")
    lines.append(f"Next: {result['next']}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true",
                        help="skip the live NIM /v1/models slug check")
    parser.add_argument("--json", action="store_true", help="emit JSON only")
    args = parser.parse_args(argv)
    result = collect(offline=args.offline)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(render(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
