"""Audit A-1: setup.py must create .env owner-only (0600), never inheriting
.env.example's mode, and must tighten a pre-existing loose .env.

The two functions are exec'd in isolation (not imported) because setup.py
runs a Python-version gate at import time; extracting the function defs
keeps this test independent of interpreter version and of setup.py's
module-level side effects.
"""
import ast
import os
import stat
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_create_env():
    tree = ast.parse((ROOT / "setup.py").read_text(encoding="utf-8"))
    keep = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in ("create_env", "_tighten_permissions")
    ]
    assert {node.name for node in keep} == {"create_env", "_tighten_permissions"}
    namespace = {"os": os}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "setup.py", "exec"), namespace)
    return namespace


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits only")
def test_create_env_is_owner_only(tmp_path):
    namespace = _load_create_env()
    namespace["BASE_DIR"] = str(tmp_path)
    example = tmp_path / ".env.example"
    example.write_text("API_KEY=example\n", encoding="utf-8")
    os.chmod(example, 0o644)

    namespace["create_env"]()

    env = tmp_path / ".env"
    assert env.read_text(encoding="utf-8") == "API_KEY=example\n"
    assert stat.S_IMODE(os.stat(env).st_mode) == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits only")
def test_existing_loose_env_is_tightened(tmp_path):
    namespace = _load_create_env()
    namespace["BASE_DIR"] = str(tmp_path)
    env = tmp_path / ".env"
    env.write_text("API_KEY=keep-me\n", encoding="utf-8")
    os.chmod(env, 0o644)

    namespace["create_env"]()

    assert env.read_text(encoding="utf-8") == "API_KEY=keep-me\n"  # contents untouched
    assert stat.S_IMODE(os.stat(env).st_mode) == 0o600
