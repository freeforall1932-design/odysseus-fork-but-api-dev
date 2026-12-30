"""Bounded swarm fan-out (Track A9): concurrency cap, budget, partial
failure, fail-fast, timeout, declaration-order merge, Hermes lane."""
import asyncio
import time

import pytest

from src.agent_swarm import (
    hermes_swarm_call,
    resolve_workers,
    run_swarm,
)


async def _run(task, workers, call, **kw):
    return [ev async for ev in run_swarm(task, workers, call, **kw)]


def _workers(*assignments):
    return resolve_workers(
        [{"role": "implementer", "assignment": a} for a in assignments])


def _assignment_of(messages):
    user = messages[1]["content"]
    return user.rsplit("Assignment:\n", 1)[-1].strip()


def test_resolve_workers_defaults_and_unknown_role():
    workers = resolve_workers([{"assignment": "one"}, {"role": "reviewer"}])
    assert [w.key for w in workers] == ["implementer-1", "reviewer-2"]
    assert workers[0].assignment == "one"
    with pytest.raises(ValueError, match="unknown swarm role"):
        resolve_workers([{"role": "nope"}])


async def test_concurrency_is_bounded():
    active = {"now": 0, "peak": 0}

    async def fake(messages):
        active["now"] += 1
        active["peak"] = max(active["peak"], active["now"])
        await asyncio.sleep(0.05)
        active["now"] -= 1
        return "ok"

    events = await _run("task", _workers("a", "b", "c", "d"), fake, max_parallel=2)
    assert active["peak"] == 2
    assert events[-1]["type"] == "done"
    assert len(events[-1]["results"]) == 4


async def test_merge_follows_declaration_not_completion_order():
    delays = {"slow": 0.15, "mid": 0.08, "fast": 0.01}

    async def fake(messages):
        name = _assignment_of(messages)
        await asyncio.sleep(delays[name])
        return f"done-{name}"

    events = await _run("task", _workers("slow", "mid", "fast"), fake, max_parallel=3)
    done = events[-1]
    assert [r["text"] for r in done["results"]] == ["done-slow", "done-mid", "done-fast"]
    assert done["merged"].index("done-slow") < done["merged"].index("done-fast")


async def test_budget_caps_dispatches_and_stops_workers():
    calls = []

    async def fake(messages):
        calls.append(1)
        return "ok"

    events = await _run("task", _workers("a", "b", "c", "d"), fake,
                        max_parallel=2, max_calls=2)
    done = events[-1]
    assert len(calls) == 2
    assert [e["type"] for e in events].count("budget") == 1
    assert done["stopped"] == "budget"
    assert len(done["results"]) == 2


async def test_one_worker_failing_does_not_kill_the_swarm():
    async def fake(messages):
        if _assignment_of(messages) == "bad":
            raise RuntimeError("429 upstream body with secret")
        return "ok"

    events = await _run("task", _workers("bad", "good"), fake, max_parallel=2)
    done = events[-1]
    failed = [e for e in events if e["type"] == "worker_failed"]
    assert len(failed) == 1 and failed[0]["worker"] == "implementer-1"
    assert "secret" not in failed[0]["message"]
    assert [r["text"] for r in done["results"]] == ["ok"]
    assert done["failures"][0]["worker"] == "implementer-1"


async def test_fail_fast_cancels_remaining_workers():
    async def fake(messages):
        if _assignment_of(messages) == "bad":
            raise RuntimeError("boom")
        await asyncio.sleep(5)
        return "late"

    started = time.monotonic()
    events = await _run("task", _workers("bad", "slow"), fake,
                        max_parallel=2, fail_fast=True)
    assert time.monotonic() - started < 2
    assert events[-1]["stopped"] == "worker_failed"
    assert events[-1]["results"] == []


async def test_per_worker_timeout_is_a_failure_not_a_hang():
    async def fake(messages):
        if _assignment_of(messages) == "slow":
            await asyncio.sleep(1)
        return "ok"

    events = await _run("task", _workers("slow", "good"), fake,
                        max_parallel=2, per_worker_timeout_s=0.05)
    done = events[-1]
    assert done["failures"][0]["worker"] == "implementer-1"
    assert "timed out" in done["failures"][0]["message"]
    assert [r["text"] for r in done["results"]] == ["ok"]


async def test_hermes_lane_call_uses_router_complete_per_worker():
    seen = []

    class FakeRouter:
        async def complete(self, group, messages, **kwargs):
            seen.append(group)
            return "lane-ok"

    call = hermes_swarm_call(FakeRouter())
    events = await _run("task", _workers("a", "b"), call, max_parallel=2)
    assert seen == ["hermes-tier-c", "hermes-tier-c"]
    assert len(events[-1]["results"]) == 2


async def test_empty_task_and_workers_are_errors():
    async def fake(messages):
        return "ok"

    assert (await _run("  ", _workers("a"), fake))[-1]["type"] == "error"
    assert (await _run("task", [], fake))[-1]["type"] == "error"


def test_swarm_route_is_registered():
    from routes.team_routes import setup_team_routes

    paths = {route.path for route in setup_team_routes().routes}
    assert "/api/swarm/run" in paths
    assert "/api/team/run" in paths
