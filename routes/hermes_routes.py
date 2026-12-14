# routes/hermes_routes.py
"""Hermes Lite harness API — auto-fill, paced, council-ready.

* ``GET /api/hermes/status`` — auto-fill summary (masked keys, tiers,
  litellm pin, pacer registry). No intervention needed when ``.env`` has
  keys: the router is already built.
* ``POST /api/hermes/autofill`` — (re)build the router from ``.env`` and
  optionally create Odysseus endpoints for NVIDIA + OpenRouter so the
  harness works with zero manual setup.
* ``POST /api/hermes/run`` — SSE ReAct run over the sandboxed workspace
  tools (``max_parallel_subagents=1``, paced, compacting).
* ``POST /api/hermes/complete`` — one paced completion via a tier group.

Admin-gated for autofill (it touches endpoints); chat-scoped for runs.
Owner always comes from the session, never the body.
"""
import asyncio
import json
import os
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core.middleware import require_admin
from src.auth_helpers import get_current_user, require_api_token_scope

logger = logging.getLogger(__name__)


class RunBody(BaseModel):
    task: str = Field(..., min_length=1, max_length=20000)
    group: str = Field("hermes-tier-c", max_length=64)
    workspace: str = Field("", max_length=500)
    max_steps: int = Field(12, ge=1, le=30)
    max_tool_calls: int = Field(20, ge=1, le=60)
    compact_at_chars: int = Field(24_000, ge=4_000, le=200_000)


class CompleteBody(BaseModel):
    group: str = Field("hermes-tier-c", max_length=64)
    messages: List[Dict[str, Any]] = Field(..., min_length=1, max_length=50)
    temperature: float = Field(0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(2000, ge=1, le=16000)


class AutofillBody(BaseModel):
    create_endpoints: bool = True


def _sse(obj: Any) -> str:
    return f"data: {json.dumps(obj)}\n\n"


def _router():
    from src.hermes_router import HermesRouter
    return HermesRouter()


def setup_hermes_routes() -> APIRouter:
    router = APIRouter(prefix="/api", tags=["hermes"])

    @router.get("/hermes/status")
    def hermes_status(request: Request):
        require_api_token_scope(request, "chat")
        from src.hermes_pacer import describe_registry
        from src import llm_pacing
        # `app_pacing` is the chat/agent path (Track E2): the same laws applied
        # to llm_core dispatches, so one status page explains every wait.
        return {
            **_router().describe(),
            "pacers": describe_registry(),
            "app_pacing": {
                "enabled": llm_pacing.pacing_enabled(),
                "paced_hosts": [host for host, _factory in llm_pacing._PACED_HOSTS],
                "openrouter_daily_cap": llm_pacing._openrouter_daily_cap(),
                "model_selector": llm_pacing.model_selector_enabled(),
            },
        }

    @router.post("/hermes/autofill")
    def hermes_autofill(request: Request, body: AutofillBody):
        require_admin(request)
        owner = get_current_user(request) or None
        from src.hermes_models import autofill_from_env
        af = autofill_from_env()
        created: List[str] = []
        if body.create_endpoints and af.ready:
            created = _create_endpoints(af, owner)
        return {**af.describe(), "created_endpoints": created,
                "litellm": __import__("src.hermes_router", fromlist=["litellm_status"]).litellm_status()}

    @router.post("/hermes/complete")
    async def hermes_complete(request: Request, body: CompleteBody):
        owner = require_api_token_scope(request, "chat")
        try:
            text = await _router().complete_with_fallback(
                body.group, body.messages, temperature=body.temperature,
                max_tokens=body.max_tokens, owner=owner)
        except Exception as exc:
            raise HTTPException(502, f"Hermes completion failed ({type(exc).__name__}).")
        return {"group": body.group, "text": text}

    @router.post("/hermes/run")
    async def hermes_run(request: Request, body: RunBody):
        owner = require_api_token_scope(request, "chat")
        from src.hermes_harness import HarnessConfig, default_call, run_harness
        from src.hermes_tools import WorkspaceTools

        root = body.workspace.strip() or os.environ.get("ODYSSEUS_WORKSPACE_DEFAULT", "").strip() or "." 
        tools = WorkspaceTools(root)
        call = default_call(group=body.group)
        cfg = HarnessConfig(max_steps=body.max_steps,
                            max_tool_calls=body.max_tool_calls,
                            compact_at_chars=body.compact_at_chars,
                            group=body.group)

        async def stream():
            try:
                async for ev in run_harness(body.task, tools, call, cfg):
                    yield _sse(ev)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("hermes run failed")
                yield _sse({"type": "error", "message": "The harness failed unexpectedly."})
            yield "data: [DONE]\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return router


def _create_endpoints(af, owner: Optional[str]) -> List[str]:
    """Create NVIDIA + OpenRouter endpoints from .env keys (idempotent)."""
    from core.database import ModelEndpoint, get_db_session
    from src.hermes_models import NVIDIA_BASE_URL, OPENROUTER_BASE_URL
    import uuid

    created: List[str] = []
    specs = []
    if af.nvidia_keys:
        specs.append(("NVIDIA NIM (Hermes)", NVIDIA_BASE_URL, af.nvidia_keys[0],
                      ["moonshotai/kimi-k3.1-pro",
                       "nvidia/nemotron-3-ultra-550b-a55b",
                       "thinkingmachines/inkling-2-small",
                       "thinkingmachines/inkling-2-mini"]))
    if af.openrouter_key:
        specs.append(("OpenRouter (Hermes)", OPENROUTER_BASE_URL, af.openrouter_key,
                      ["nvidia/nemotron-3-ultra:free",
                       "nvidia/nemotron-3.5-super-vl:free",
                       "nvidia/nemotron-3.5-lightning:free"]))
    with get_db_session() as db:
        for name, base_url, api_key, models in specs:
            existing = (db.query(ModelEndpoint)
                        .filter(ModelEndpoint.base_url == base_url)
                        .filter(ModelEndpoint.owner == owner)
                        .first())
            if existing is not None:
                continue
            ep = ModelEndpoint(id=f"ep-{uuid.uuid4().hex[:8]}", name=name,
                               base_url=base_url, api_key=api_key,
                               is_enabled=True, owner=owner,
                               pinned_models=json.dumps(models))
            db.add(ep)
            created.append(name)
    return created
