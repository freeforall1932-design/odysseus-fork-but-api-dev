"""Chatbox AI provider-hub helpers (connectGroups / licenseQuotaText) under Node."""
import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parent.parent
_SRC = _REPO / "static" / "js" / "providerHub.js"
_HAS_NODE = shutil.which("node") is not None


def _run(script: str):
    proc = subprocess.run(
        ["node", "--input-type=module"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(_REPO),
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip())


def _module_script(tmp_path: Path, body: str) -> str:
    module = tmp_path / "providerHub.mjs"
    module.write_text(_SRC.read_text(encoding="utf-8"), encoding="utf-8")
    return textwrap.dedent(
        f"""
        import {{ connectGroups, licenseQuotaText }} from {json.dumps(module.as_uri())};
        {body}
        """
    )


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_connect_groups_splits_gateways_and_keeps_the_selection(tmp_path):
    discovery = {
        "base_url": "https://api.chatboxai.app/gateway/openai/v1",
        "variants": [
            {"api_style": "openai", "base_url": "https://api.chatboxai.app/gateway/openai/v1",
             "model_ids": ["gpt-5.2", "o4-mini"]},
            {"api_style": "anthropic", "base_url": "https://api.chatboxai.app/gateway/anthropic/v1",
             "model_ids": ["claude-sonnet-4.5"]},
        ],
        "models": [
            {"id": "gpt-5.2", "supported": True},
            {"id": "o4-mini", "supported": True},
            {"id": "claude-sonnet-4.5", "supported": True},
            {"id": "gemini-2.5-flash", "supported": False},
        ],
    }
    groups = _run(_module_script(tmp_path, f"""
        console.log(JSON.stringify(connectGroups({json.dumps(discovery)}, ["gpt-5.2", "claude-sonnet-4.5"])));
    """))
    assert groups == [
        {"api_style": "openai", "label": "", "base_url": "https://api.chatboxai.app/gateway/openai/v1",
         "model_ids": ["gpt-5.2"]},
        {"api_style": "anthropic", "label": "", "base_url": "https://api.chatboxai.app/gateway/anthropic/v1",
         "model_ids": ["claude-sonnet-4.5"]},
    ]


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_connect_groups_falls_back_for_regular_providers(tmp_path):
    discovery = {
        "base_url": "https://openrouter.ai/api/v1",
        "models": [
            {"id": "a", "supported": True},
            {"id": "b", "supported": False},
            {"id": "c"},
        ],
    }
    groups = _run(_module_script(tmp_path, f"""
        console.log(JSON.stringify(connectGroups({json.dumps(discovery)}, ["a", "b", "c"])));
    """))
    assert groups == [{"api_style": "openai", "label": "", "base_url": "https://openrouter.ai/api/v1",
                       "model_ids": ["a", "c"]}]


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_license_quota_text_is_plain_and_hides_missing_numbers(tmp_path):
    summary = {"plan": "pro", "expires_at": "2027-01-31T00:00:00Z",
               "quotas": {"unified_used": 12300, "unified_limit": 50000, "remaining_images": 34}}
    text = _run(_module_script(tmp_path, f"""
        console.log(JSON.stringify(licenseQuotaText({json.dumps(summary)})));
    """))
    assert "Quota 12.3k/50k" in text
    assert "34 images left" in text
    assert "2027-01-31" in text
    empty = _run(_module_script(tmp_path, """
        console.log(JSON.stringify(licenseQuotaText({})));
    """))
    assert empty == ""


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_pool_key_label_summarises_health(tmp_path):
    module = tmp_path / "providerHub.mjs"
    module.write_text(_SRC.read_text(encoding="utf-8"), encoding="utf-8")
    script = textwrap.dedent(
        f"""
        import {{ poolKeyLabel }} from {json.dumps(module.as_uri())};
        console.log(JSON.stringify({{
          primary: poolKeyLabel({{ masked: 'sk-abc…1234', label: 'primary', persisted: false }}),
          cooling: poolKeyLabel({{ masked: 'sk-d…9999', label: 'backup', persisted: true,
                                   cooling_down: true, cooldown_seconds: 42, last_status: 429 }}),
          healthy: poolKeyLabel({{ masked: 'sk-e…8888', persisted: true, successes: 7 }}),
          failing: poolKeyLabel({{ masked: 'sk-f…7777', persisted: true, failures: 1 }}),
        }}));
        """
    )
    out = _run(script)
    assert out["primary"] == "sk-abc…1234 · primary"
    assert out["cooling"] == "sk-d…9999 · backup · cooling 42s (429)"
    assert out["healthy"] == "sk-e…8888 · ok"
    assert out["failing"] == "sk-f…7777 · 1 failure"


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_is_chatbox_endpoint_url_matches_known_gateway_hosts(tmp_path):
    module = tmp_path / "providerHub.mjs"
    module.write_text(_SRC.read_text(encoding="utf-8"), encoding="utf-8")
    script = textwrap.dedent(
        f"""
        import {{ isChatboxEndpointUrl }} from {json.dumps(module.as_uri())};
        console.log(JSON.stringify({{
          gateway: isChatboxEndpointUrl('https://api.chatboxai.app/gateway/openai/v1'),
          apex: isChatboxEndpointUrl('https://chatboxai.app/gateway/anthropic/v1'),
          mirror: isChatboxEndpointUrl('https://api.ai-chatbox.com/gateway/openai/v1'),
          upper: isChatboxEndpointUrl('https://API.CHATBOXAI.APP/v1'),
          lookalike: isChatboxEndpointUrl('https://api.chatboxai.app.evil.test/v1'),
          other: isChatboxEndpointUrl('https://api.openai.com/v1'),
          empty: isChatboxEndpointUrl(''),
          garbage: isChatboxEndpointUrl('not a url'),
        }}));
        """
    )
    out = _run(script)
    assert out == {
        "gateway": True,
        "apex": True,
        "mirror": True,
        "upper": True,
        "lookalike": False,
        "other": False,
        "empty": False,
        "garbage": False,
    }


def _team_script(tmp_path: Path, body: str) -> str:
    module = tmp_path / "providerHubTeam.mjs"
    module.write_text(_SRC.read_text(encoding="utf-8"), encoding="utf-8")
    return textwrap.dedent(
        f"""
        import {{ teamEventState, teamBudgetLine, teamRoleLabel, TEAM_ROLES }} from {json.dumps(module.as_uri())};
        {body}
        """
    )


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_team_role_labels_and_defaults(tmp_path):
    out = _run(_team_script(tmp_path, """
        console.log(JSON.stringify({
          keys: TEAM_ROLES.map((r) => r.key),
          labels: TEAM_ROLES.map((r) => teamRoleLabel(r.key)),
          unknown: teamRoleLabel('nope'),
        }));
    """))
    assert out["keys"] == ["architect", "implementer", "reviewer"]
    assert out["labels"] == ["Architect", "Implementer", "Reviewer"]
    assert out["unknown"] == "nope"


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_team_event_state_tracks_revisions_and_budget(tmp_path):
    out = _run(_team_script(tmp_path, """
        const events = [
          { type: 'start', roles: ['architect','implementer','reviewer'], max_calls: 10, max_revisions: 2 },
          { type: 'role_done', role: 'architect', text: 'plan' },
          { type: 'revision', round: 1, max_rounds: 2, used: 4, limit: 10 },
          { type: 'role_done', role: 'implementer', text: 'v2', revision: 1 },
        ];
        const mid = teamEventState(events);
        const done = teamEventState(events, { type: 'done', merged: 'M', calls: 6, limit: 10, revisions: 1, verdict: 'APPROVE', stopped: '' });
        const capped = teamEventState(events, { type: 'done', merged: 'M', calls: 10, limit: 10, revisions: 2, verdict: 'REVISE', stopped: 'budget' });
        console.log(JSON.stringify({
          mid, done, capped,
          lineDone: teamBudgetLine(done),
          lineCapped: teamBudgetLine(capped),
        }));
    """))
    assert out["mid"]["roles"]["architect"] == "plan"
    assert out["mid"]["round"] == 1
    assert out["mid"]["limit"] == 10
    assert out["done"]["status"] == "done"
    assert out["done"]["verdict"] == "APPROVE"
    assert out["done"]["used"] == 6
    assert out["capped"]["status"] == "budget"
    assert "calls 6/10" in out["lineDone"]
    assert "APPROVE" in out["lineDone"]
    assert "stopped at call cap" in out["lineCapped"]


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_team_event_state_reports_failure(tmp_path):
    out = _run(_team_script(tmp_path, """
        const s = teamEventState([{ type: 'role_failed', role: 'reviewer', message: 'nope' }]);
        console.log(JSON.stringify(s));
    """))
    assert out["status"] == "failed"
    assert out["roles"]["reviewer"] == "Failed: nope"


def _hermes_script(tmp_path: Path, body: str) -> str:
    module = tmp_path / "providerHubHermes.mjs"
    module.write_text(_SRC.read_text(encoding="utf-8"), encoding="utf-8")
    return textwrap.dedent(
        f"""
        import {{ hermesStepRow, hermesRunState, hermesBudgetText, hermesStatusText }} from {json.dumps(module.as_uri())};
        {body}
        """
    )


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_hermes_step_rows(tmp_path):
    out = _run(_hermes_script(tmp_path, """
        console.log(JSON.stringify({
          step: hermesStepRow({ type: 'step', step: 2, text: 'thinking' }),
          toolOk: hermesStepRow({ type: 'tool', name: 'read_file', ok: true, output: 'hi' }),
          toolErr: hermesStepRow({ type: 'tool', name: 'run_cmd', ok: false, error: 'nope' }),
          done: hermesStepRow({ type: 'done', final: 'finished' }),
          error: hermesStepRow({ type: 'error', message: 'stopped early' }),
          noise: hermesStepRow({ type: 'start' }),
        }));
    """))
    assert out["step"]["label"] == "step 2"
    assert out["toolOk"]["cls"] == "ok" and out["toolOk"]["label"] == "read_file"
    assert out["toolErr"]["cls"] == "err" and "failed" in out["toolErr"]["label"]
    assert out["done"]["kind"] == "done" and out["done"]["text"] == "finished"
    assert out["error"]["cls"] == "err"
    assert out["noise"] is None


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_hermes_run_state_counts_caps(tmp_path):
    out = _run(_hermes_script(tmp_path, """
        let s = hermesRunState({}, { type: 'start', max_steps: 12, max_tool_calls: 20 });
        s = hermesRunState(s, { type: 'step', step: 1 });
        s = hermesRunState(s, { type: 'tool', name: 'ls', ok: true });
        s = hermesRunState(s, { type: 'tool', name: 'ls', ok: true });
        const mid = { ...s, text: hermesBudgetText(s) };
        const done = hermesRunState(s, { type: 'done', steps: 4, tool_calls: 3, compactions: 1, final: 'x' });
        console.log(JSON.stringify({ mid, done, doneText: hermesBudgetText(done), before: hermesBudgetText({}) }));
    """))
    assert out["mid"]["steps"] == 1
    assert out["mid"]["toolCalls"] == 2
    assert out["mid"]["text"] == "1/12 steps · 2/20 tool calls"
    assert out["done"]["status"] == "done"
    assert out["done"]["toolCalls"] == 3
    assert "1 compaction" in out["doneText"]
    assert out["before"] == ""


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_hermes_status_line(tmp_path):
    out = _run(_hermes_script(tmp_path, """
        console.log(JSON.stringify({
          live: hermesStatusText({ degraded: false, litellm: { ok: true, version: '1.113.4' }, nvidia_key_count: 2, openrouter_configured: true, openrouter_daily_cap: 50, app_pacing: { enabled: true } }),
          degraded: hermesStatusText({ degraded: true, nvidia_key_count: 0, app_pacing: { enabled: false } }),
          empty: hermesStatusText(null),
        }));
    """))
    assert "litellm 1.113.4" in out["live"]
    assert "2 NVIDIA keys" in out["live"]
    assert "OpenRouter 50/day" in out["live"]
    assert "llm_core fallback" in out["degraded"]
    assert "pacing off" in out["degraded"]
    assert out["empty"] == ""


# --------------------------------------------------------------------------- E3: build my council (node)
def _council_script(tmp_path: Path, body: str) -> str:
    module = tmp_path / "providerHubCouncil.mjs"
    module.write_text(_SRC.read_text(encoding="utf-8"), encoding="utf-8")
    return textwrap.dedent(
        f"""
        import {{ councilFromBuild }} from {json.dumps(module.as_uri())};
        {body}
        """
    )


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_council_from_build_keeps_only_resolvable_refs(tmp_path):
    pool = [
        {"endpoint_id": "or", "model": "meta/llama:free", "label": "Llama"},
        {"endpoint_id": "loc", "model": "qwen3:4b", "label": "Local"},
    ]
    built = {
        "members": [
            {"ref": "or::meta/llama:free", "persona": "researcher",
             "fallbacks": ["loc::qwen3:4b", "ghost::gone", "or::meta/llama:free"]},
            {"ref": "ghost::gone", "persona": "logician"},
        ],
        "chair": "loc::qwen3:4b",
        "chair_fallbacks": ["ghost::gone", "or::meta/llama:free"],
        "note": "2 seats.",
    }
    out = _run(_council_script(tmp_path, f"""
        console.log(JSON.stringify(councilFromBuild({json.dumps(built)}, {json.dumps(pool)})));
    """))
    assert [m["ref"] for m in out["members"]] == ["or::meta/llama:free"]
    assert out["members"][0]["fallbacks"] == ["loc::qwen3:4b"]
    assert out["chair"] == "loc::qwen3:4b"
    assert out["chairFallbacks"] == ["or::meta/llama:free"]
    assert out["note"] == "2 seats."


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_council_from_build_drops_a_chair_missing_from_the_pool_and_notes_a_single_endpoint(tmp_path):
    pool = [{"endpoint_id": "or", "model": "meta/llama:free"}]
    built = {
        "members": [{"ref": "or::meta/llama:free", "persona": "researcher"}],
        "chair": "gone::m", "chair_fallbacks": ["gone::n"],
        "note": "1 seat.",
        "rpm": {"single_endpoint": True, "note": "All seats are on one endpoint."},
    }
    out = _run(_council_script(tmp_path, f"""
        console.log(JSON.stringify({{
          built: councilFromBuild({json.dumps(built)}, {json.dumps(pool)}),
          empty: councilFromBuild(null, {json.dumps(pool)}),
        }}));
    """))
    assert [m["ref"] for m in out["built"]["members"]] == ["or::meta/llama:free"]
    assert out["built"]["chair"] == ""                    # chair not in the pool
    assert out["built"]["chairFallbacks"] == []
    assert "one endpoint" in out["built"]["note"]
    assert out["empty"]["members"] == [] and out["empty"]["note"] == ""


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_council_from_build_note_includes_single_endpoint_warning(tmp_path):
    pool = [{"endpoint_id": "or", "model": "m"}]
    built = {"members": [], "chair": "", "note": "1 seat.",
             "rpm": {"single_endpoint": True, "note": "All seats are on one endpoint."}}
    out = _run(_council_script(tmp_path, f"""
        console.log(JSON.stringify(councilFromBuild({json.dumps(built)}, {json.dumps(pool)})));
    """))
    assert "one endpoint" in out["note"]


def _cost_script(tmp_path: Path, body: str) -> str:
    module = tmp_path / "providerHubCost.mjs"
    module.write_text(_SRC.read_text(encoding="utf-8"), encoding="utf-8")
    return textwrap.dedent(
        f"""
        import {{ councilCostText }} from {json.dumps(module.as_uri())};
        {body}
        """
    )


@pytest.mark.skipif(not _HAS_NODE, reason="node binary not on PATH")
def test_council_cost_text_says_when_seats_share_one_endpoint(tmp_path):
    out = _run(_cost_script(tmp_path, """
        console.log(JSON.stringify({
          one: councilCostText(5, [{ ref: 'or::a' }, { ref: 'or::b' }]),
          two: councilCostText(5, [{ ref: 'or::a' }, { ref: 'nv::b' }]),
          none: councilCostText(5, []),
        }));
    """))
    assert "one endpoint" in out["one"] and "queue" in out["one"]
    assert "2 endpoints" in out["two"] and "parallel" in out["two"]
    assert out["none"] == ""
