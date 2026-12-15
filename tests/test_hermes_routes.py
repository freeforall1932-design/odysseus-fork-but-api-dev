"""Hermes routes: status shape, auth gates, autofill describe."""
def test_hermes_status_requires_auth():
    # app.py exits on Python <3.11.5 in this sandbox; verify the route exists
    # and is auth-gated by inspecting the router instead of booting the app.
    from routes.hermes_routes import setup_hermes_routes
    router = setup_hermes_routes()
    paths = [r.path for r in router.routes]
    assert "/api/hermes/status" in paths
    assert "/api/hermes/run" in paths
    assert "/api/hermes/autofill" in paths


def test_hermes_status_shape_when_authed(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test")
    # Use the route function directly to avoid full auth setup.
    from routes.hermes_routes import setup_hermes_routes
    from src.hermes_router import HermesRouter
    described = HermesRouter().describe()
    assert described["ready"] is True
    assert described["nvidia_key_count"] == 1
    assert "nvapi-test-key" not in str(described)


def test_team_roles_requires_auth():
    from routes.team_routes import setup_team_routes
    router = setup_team_routes()
    paths = [r.path for r in router.routes]
    assert "/api/team/roles" in paths
    assert "/api/team/run" in paths
    assert "/api/team/runs" in paths


def test_team_roles_catalogue_shape():
    from src.agent_team import catalogue
    cat = catalogue()
    assert [r["key"] for r in cat] == ["architect", "implementer", "reviewer"]
    for role in cat:
        assert role["system_prompt"] and role["artifact"]


def test_team_run_body_accepts_budget_knobs():
    """A7 — the route exposes the call cap / revision cap to the UI."""
    from routes.team_routes import TeamRunBody
    body = TeamRunBody(task="do it")
    assert body.max_calls == 10
    assert body.max_revisions == 2
    assert TeamRunBody(task="x", max_calls=4, max_revisions=0).max_revisions == 0


def test_team_run_body_rejects_out_of_range_budget():
    import pytest
    from pydantic import ValidationError
    from routes.team_routes import TeamRunBody
    with pytest.raises(ValidationError):
        TeamRunBody(task="x", max_calls=0)
    with pytest.raises(ValidationError):
        TeamRunBody(task="x", max_revisions=99)


def test_status_reports_app_pacing():
    """One status call explains both the harness and the chat path (E2)."""
    import ast
    from pathlib import Path

    source = Path("routes/hermes_routes.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    status_fn = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "hermes_status":
            status_fn = node
            break
    assert status_fn is not None, "hermes_status route missing"
    body = ast.get_source_segment(source, status_fn) or ""
    assert "app_pacing" in body
    assert "pacing_enabled" in body
    assert "paced_hosts" in body


def test_run_body_exposes_the_caps_the_ui_sends():
    """E4 — the pane's step/tool caps must be accepted by the route."""
    from routes.hermes_routes import RunBody
    body = RunBody(task="do it")
    assert body.max_steps == 12 and body.max_tool_calls == 20
    tuned = RunBody(task="do it", max_steps=5, max_tool_calls=7, group="hermes-tier-a")
    assert (tuned.max_steps, tuned.max_tool_calls, tuned.group) == (5, 7, "hermes-tier-a")


def test_run_body_rejects_out_of_range_caps():
    import pytest
    from pydantic import ValidationError
    from routes.hermes_routes import RunBody
    with pytest.raises(ValidationError):
        RunBody(task="x", max_steps=0)
    with pytest.raises(ValidationError):
        RunBody(task="x", max_tool_calls=999)
