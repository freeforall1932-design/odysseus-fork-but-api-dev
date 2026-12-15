"""Agent team (Track A1+A2+A3): catalogue, runner, brief, memory degrade."""
import asyncio
import json

from src.agent_team import (
    DEFAULT_ROLES,
    build_brief,
    catalogue,
    resolve_roles,
    run_team,
)


def test_catalogue_is_json_serialisable():
    cat = catalogue()
    assert [r["key"] for r in cat] == ["architect", "implementer", "reviewer"]
    json.dumps(cat)  # must not raise
    for role in DEFAULT_ROLES:
        assert role.system_prompt.strip()
        assert role.artifact.strip()
    assert len({r.key for r in DEFAULT_ROLES}) == 3


def test_resolve_roles():
    assert [r.key for r in resolve_roles(None)] == ["architect", "implementer", "reviewer"]
    assert [r.key for r in resolve_roles(["reviewer", "architect"])] == ["reviewer", "architect"]
    assert [r.key for r in resolve_roles(["nope"])] == ["architect", "implementer", "reviewer"]


def test_brief_accumulates_and_truncates():
    brief = build_brief("do x", [{"role": "architect", "artifact": "goal", "text": "plan"}])
    assert "do x" in brief and "plan" in brief
    long_brief = build_brief("t", [{"role": "r", "artifact": "a", "text": "x" * 50_000}])
    assert "truncated" in long_brief


async def _run(task, roles, call, **kw):
    return [ev async for ev in run_team(task, roles, call, **kw)]


def test_sequential_order_and_brief_accumulation():
    seen = []

    async def fake(messages):
        seen.append(messages[1]["content"])
        return f"OUT-{len(seen)}"

    events = asyncio.run(_run("build it", list(DEFAULT_ROLES), fake))
    assert [e["type"] for e in events] == [
        "start", "role_start", "role_done", "role_start", "role_done",
        "role_start", "role_done", "done"]
    assert events[-1]["merged"].count("## ") == 3
    # Second role sees the first role's artifact.
    assert "OUT-1" in seen[1]
    assert "OUT-2" in seen[2]


def test_role_failure_stops_run_with_safe_message():
    async def fake(messages):
        raise RuntimeError("429 upstream body with secret")

    events = asyncio.run(_run("x", list(DEFAULT_ROLES), fake))
    assert events[-1]["type"] == "role_failed"
    assert events[-1]["role"] == "architect"
    assert "secret" not in events[-1]["message"]  # never leaks raw body


def test_empty_output_fails_role():
    async def fake(messages):
        return "   "

    events = asyncio.run(_run("x", list(DEFAULT_ROLES), fake))
    assert events[-1]["type"] == "role_failed"


def test_memory_degrades_to_brief_only():
    class DeadStore:
        healthy = False

    async def fake(messages):
        return "ok"

    events = asyncio.run(_run("x", list(DEFAULT_ROLES)[:1], fake, memory_store=DeadStore()))
    assert events[-1]["type"] == "done"  # unhealthy store never blocks


def test_memory_persists_and_retrieves():
    class FakeStore:
        healthy = True

        def __init__(self):
            self.added = {}

        def add(self, memory_id, text):
            self.added[memory_id] = text

        def search(self, query, k=3):
            return [{"memory_id": mid} for mid in self.added]

    store = FakeStore()

    async def fake(messages):
        return "artifact"

    events = asyncio.run(_run("x", list(DEFAULT_ROLES)[:1], fake, memory_store=store))
    assert events[-1]["type"] == "done"
    assert any(k.startswith("team:") for k in store.added)


# ---------------------------------------------------------------------------
# A7 — reviewer REVISE loop
# ---------------------------------------------------------------------------

from src.agent_team import (  # noqa: E402
    DEFAULT_MAX_CALLS,
    needs_revision,
    parse_verdict,
    revision_brief,
)


def test_parse_verdict_last_token_wins():
    assert parse_verdict("All good. APPROVE") == "APPROVE"
    assert parse_verdict("Issues:\n- x\nREVISE") == "REVISE"
    assert parse_verdict("End with APPROVE or REVISE") == "REVISE"
    assert parse_verdict("no verdict here") == ""
    assert needs_revision("REVISE: fix the import") is True
    assert needs_revision("APPROVE — ship it") is False


def test_revision_brief_carries_issues():
    brief = revision_brief("BASE", "REVISE: wrong return type", 1)
    assert "BASE" in brief and "wrong return type" in brief
    assert "revision round 1" in brief


def test_one_revision_round_then_approve():
    calls = []

    async def fake(messages):
        system = messages[0]["content"]
        calls.append(system)
        if "Reviewer" in system:
            # first review demands a change, second approves
            if sum(1 for c in calls if "Reviewer" in c) == 1:
                return "Issues: needs a test.\nREVISE"
            return "Looks good.\nAPPROVE"
        if "Revision round" in messages[1]["content"]:
            return "ARTIFACT v2"
        return "ARTIFACT"

    events = asyncio.run(_run("do it", list(DEFAULT_ROLES), fake))
    types = [e["type"] for e in events]
    assert "revision" in types
    assert types[-1] == "done"
    done = events[-1]
    assert done["revisions"] == 1
    assert done["verdict"] == "APPROVE"
    # architect + implementer + reviewer, then implementer + reviewer = 5 calls
    assert done["calls"] == 5


def test_revision_cap_stops_after_two_rounds():
    async def fake(messages):
        if "Reviewer" in messages[0]["content"]:
            return "Still broken.\nREVISE"
        return "ARTIFACT"

    events = asyncio.run(_run("do it", list(DEFAULT_ROLES), fake))
    done = events[-1]
    assert done["type"] == "done"
    assert done["revisions"] == 2  # max_revisions default
    assert done["verdict"] == "REVISE"


def test_call_cap_is_enforced_and_surfaced():
    async def fake(messages):
        if "Reviewer" in messages[0]["content"]:
            return "REVISE"
        return "ARTIFACT"

    events = asyncio.run(_run("do it", list(DEFAULT_ROLES), fake, max_calls=3))
    assert any(e["type"] == "budget" for e in events)
    assert events[-1]["type"] == "done"
    assert events[-1]["calls"] == 3
    assert events[-1]["stopped"] == "budget"


def test_approval_first_time_makes_no_revision():
    async def fake(messages):
        return "APPROVE" if "Reviewer" in messages[0]["content"] else "ARTIFACT"

    events = asyncio.run(_run("do it", list(DEFAULT_ROLES), fake))
    assert not any(e["type"] == "revision" for e in events)
    assert events[-1]["revisions"] == 0
    assert events[-1]["verdict"] == "APPROVE"


# ---------------------------------------------------------------------------
# A8 — parallel roles
# ---------------------------------------------------------------------------

def _two_reviewer_roles():
    from src.agent_team import Role
    return [
        Role("impl", "Implementer", "You are the Implementer.", "change"),
        Role("rev1", "Reviewer A", "You are Reviewer A.", "verdict", parallel_safe=True),
        Role("rev2", "Reviewer B", "You are Reviewer B.", "verdict", parallel_safe=True),
    ]


def test_parallel_roles_start_before_finishing_and_keep_order():
    started = []
    finished = []

    async def fake(messages):
        label = messages[0]["content"]
        started.append(label)
        if "Reviewer" in label:
            await asyncio.sleep(0.02)
            finished.append(label)
        else:
            finished.append(label)
        return f"OUT {label[-12:]}"

    events = asyncio.run(_run("x", _two_reviewer_roles(), fake))
    roles_seq = [e["role"] for e in events if e["type"] == "role_done"]
    assert roles_seq == ["impl", "rev1", "rev2"], "order must follow declaration"
    # Both reviewers must have been in flight at the same time: the second
    # reviewer starts before the first finishes.
    assert len([s for s in started if "Reviewer" in s]) == 2
    # role_start for both reviewers comes before their role_done events
    types = [(e["type"], e["role"]) for e in events if e["type"] in ("role_start", "role_done")]
    first_rev_done = next(i for i, (t, r) in enumerate(types) if t == "role_done" and r == "rev1")
    second_rev_start = next(i for i, (t, r) in enumerate(types) if t == "role_start" and r == "rev2")
    assert second_rev_start < first_rev_done


def test_parallel_batch_reports_a_failure():
    async def fake(messages):
        label = messages[0]["content"]
        if "Reviewer B" in label:
            raise RuntimeError("boom")
        return "ok"

    events = asyncio.run(_run("x", _two_reviewer_roles(), fake))
    assert events[-1]["type"] == "role_failed"
    assert events[-1]["role"] == "rev2"
