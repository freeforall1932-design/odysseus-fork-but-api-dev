"""Deterministic self-test for the Hermes harness (no network, no keys).

Run:  python verify_harness.py
Covers pacer timing, 429 failover (daily-cap refusal), and the tool loop
with a fake model. The standalone twin lives in hermes-lite-harness/.
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
import time

from src.hermes_harness import HarnessConfig, run_harness
from src.hermes_pacer import (
    DailyCapExceeded,
    KeyPacer,
    PacerConfig,
    PacerPool,
    litellm_version_ok,
    nvidia_config,
    openrouter_free_config,
)
from src.hermes_tools import WorkspaceTools


def test_pacer_min_interval():
    pacer = KeyPacer("nvapi-test-key-0001", nvidia_config())
    start = time.monotonic()
    pacer.acquire()
    pacer.acquire()
    elapsed = time.monotonic() - start
    assert elapsed >= 1.55, f"second dispatch too early: {elapsed:.2f}s"


def test_pacer_rpm_window():
    """The sliding 60s window blocks the (rpm+1)-th dispatch without sleeping."""
    cfg = PacerConfig(rpm=2, min_interval=0.0, max_parallel=1)
    pacer = KeyPacer("nvapi-test-key-0002", cfg)
    pacer.acquire()
    pacer.acquire()
    allowed, wait = pacer.try_acquire()
    assert not allowed, "third dispatch in the 60s window must be refused"
    assert wait >= 55.0, f"window wait too short: {wait:.1f}s"
    assert pacer.describe()["in_window_60s"] == 2


def test_daily_cap_refuses_before_dispatch():
    cfg = PacerConfig(rpm=100, min_interval=0.0, max_parallel=1, daily_cap=2)
    pacer = KeyPacer("sk-or-v1-test-key", cfg)
    pacer.acquire()
    pacer.acquire()
    try:
        pacer.acquire()
    except DailyCapExceeded:
        pass
    else:
        raise AssertionError("daily cap did not refuse the third dispatch")


def test_pool_round_robin():
    pool = PacerPool([KeyPacer("nvapi-key-a", nvidia_config()),
                      KeyPacer("nvapi-key-b", nvidia_config())])
    first, second, third = pool.next_pacer(), pool.next_pacer(), pool.next_pacer()
    assert first.fingerprint != second.fingerprint
    assert third.fingerprint == first.fingerprint


def test_litellm_pin():
    assert not litellm_version_ok("1.100.4")  # still admitted GHSA-237m (fixed 1.101.0)
    assert litellm_version_ok("1.114.2")
    assert not litellm_version_ok("1.82.9")  # floor admits 20 advisories
    assert not litellm_version_ok("1.82.7")
    assert not litellm_version_ok("1.82.8")
    assert not litellm_version_ok(None)


def test_tool_loop():
    with tempfile.TemporaryDirectory() as tmp:
        tools = WorkspaceTools(tmp)
        assert tools.write_file("a.txt", "hello")["ok"]
        assert tools.read_file("a.txt")["output"] == "hello"
        assert tools.edit_patch("a.txt", "hello", "world")["ok"]
        assert tools.read_file("a.txt")["output"] == "world"
        assert tools.list_dir(".")["ok"]
        assert not tools.read_file("../escape.txt")["ok"]  # workspace confinement


async def _fake_harness_run():
    calls = {"n": 0}

    async def fake_call(messages, tools):
        calls["n"] += 1
        if calls["n"] == 1:
            return '```json\n{"tool": "write_file", "args": {"path": "out.txt", "content": "done"}}\n```'
        return "Task complete."

    with tempfile.TemporaryDirectory() as tmp:
        tools = WorkspaceTools(tmp)
        events = [ev async for ev in run_harness("write out.txt", tools, fake_call,
                                                  HarnessConfig(max_steps=5))]
        assert events[-1]["type"] == "done", events
        assert tools.read_file("out.txt")["output"] == "done"


def test_harness_loop():
    asyncio.run(_fake_harness_run())


def test_429_failover_no_retry():
    cfg = openrouter_free_config(daily_cap=1)
    pacer = KeyPacer("sk-or-v1-failover-key", cfg)
    pacer.acquire()
    try:
        pacer.acquire()
    except DailyCapExceeded:
        return
    raise AssertionError("expected DailyCapExceeded (failover, no retry)")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as exc:
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
