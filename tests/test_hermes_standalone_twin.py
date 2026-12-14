"""The standalone `hermes-lite-harness/` twin must not drift from `src/hermes_*.py`."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "sync_hermes_standalone.py"


def test_sync_script_exists():
    assert SCRIPT.is_file(), "scripts/sync_hermes_standalone.py is missing"


def test_standalone_twin_is_current():
    result = subprocess.run([sys.executable, str(SCRIPT), "--check"],
                            cwd=str(ROOT), capture_output=True, text=True)
    assert result.returncode == 0, (
        "hermes-lite-harness is out of date:\n"
        f"{result.stdout}{result.stderr}\n"
        "fix: python scripts/sync_hermes_standalone.py"
    )


def test_standalone_modules_have_no_src_imports():
    offenders = []
    for path in sorted((ROOT / "hermes-lite-harness").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("from src.") or stripped.startswith("import src"):
                offenders.append(f"{path.name}: {stripped}")
    assert not offenders, f"src.* imports left in the standalone twin: {offenders}"


def test_standalone_files_compile():
    harness_dir = ROOT / "hermes-lite-harness"
    modules = sorted(p.name for p in harness_dir.glob("*.py"))
    assert "pacer.py" in modules and "harness.py" in modules
    result = subprocess.run([sys.executable, "-m", "py_compile", *modules],
                            cwd=str(harness_dir), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_standalone_verify_passes():
    harness_dir = ROOT / "hermes-lite-harness"
    result = subprocess.run([sys.executable, "verify_harness.py"],
                            cwd=str(harness_dir), capture_output=True, text=True)
    assert result.returncode == 0, f"{result.stdout}{result.stderr}"
    assert "8/8 passed" in result.stdout, result.stdout
