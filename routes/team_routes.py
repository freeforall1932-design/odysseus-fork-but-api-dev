# routes/team_routes.py
"""In-app agent team API (Track A5) — SSE run + history + role catalogue.

* ``POST /api/team/run`` — SSE stream (``text/event-stream``), admin-gated,
  owner from the session (never the body). Persists the run + steps.
* ``GET /api/team/runs`` / ``GET /api/team/runs/{id}`` — history (owner
  scoped; admin sees all).
* ``GET /api/team/roles`` — catalogue for the UI.
"""
import asyncio
import json
import logging
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core.middleware import require_admin
from src.auth_helpers import get_current_user, require_api_token_scope

logger = logging.getLogger(__name__)


class TeamRunBody(BaseModel):
    task: str = Field(..., min_length=1, max_length=20000)
    roles: List[str] = Field(default_factory=list, max_length=8)
    # A7 — run-wide budget. Caps total dispatch count so a REVISE loop cannot
    # queue dozens of paced calls; surfaced to the UI in the `start` event.
    max_calls: int = Field(default=10, ge=1, le=40)
    max_revisions: int = Field(default=2, ge=0, le=5)


def _sse(obj: Any) -> str:
    return f"data: {json.dumps(obj)}\n\n"


def _is_admin(request: Request) -> bool:
    try:
        require_admin(request)
        return True
    except Exception:
        return False


def _run_row(row) -> Dict[str, Any]:
    return {"id": row.id, "owner": row.owner, "task": (row.task or "")[:500],
            "status": row.status, "merged": row.merged or "",
            "error": row.error or "",
            "created_at": row.created_at.isoformat() if row.created_at else None}


def setup_team_routes() -> APIRouter:
    router = APIRouter(prefix="/api", tags=["team"])

    @router.get("/team/roles")
    def team_roles(request: Request):
        require_api_token_scope(request, "chat")
        from src.agent_team import catalogue
        return {"roles": catalogue()}

    @router.get("/team/runs")
    def team_runs(request: Request):
        owner = require_api_token_scope(request, "chat")
        from core.database import AgentTeamRun, get_db_session
        with get_db_session() as db:
            q = db.query(AgentTeamRun).order_by(AgentTeamRun.created_at.desc()).limit(50)
            if not _is_admin(request) and owner:
                q = q.filter(AgentTeamRun.owner == owner)
            return {"runs": [_run_row(r) for r in q.all()]}

    @router.get("/team/runs/{run_id}")
    def team_run_detail(request: Request, run_id: str):
        owner = require_api_token_scope(request, "chat")
        from core.database import AgentTeamRun, AgentTeamStep, get_db_session
        with get_db_session() as db:
            row = db.query(AgentTeamRun).filter(AgentTeamRun.id == run_id).first()
            if row is None or (not _is_admin(request) and owner and row.owner != owner):
                raise HTTPException(404, "Run not found.")
            steps = (db.query(AgentTeamStep).filter(AgentTeamStep.run_id == run_id)
                     .order_by(AgentTeamStep.id).all())
            detail = _run_row(row)
            detail["steps"] = [{"role": s.role, "output": s.output or "",
                                "error": s.error or "", "tokens": s.tokens} for s in steps]
            return detail

    @router.post("/team/run")
    async def team_run(request: Request, body: TeamRunBody):
        require_admin(request)
        owner = get_current_user(request) or None
        from core.database import AgentTeamRun, AgentTeamStep, get_db_session
        from src.agent_team import default_team_call, resolve_roles, run_team

        roles = resolve_roles(body.roles)
        run_id = f"run-{uuid.uuid4().hex[:8]}"
        with get_db_session() as db:
            db.add(AgentTeamRun(id=run_id, owner=owner, task=body.task.strip(),
                                status="running"))
        call = default_team_call(owner=owner)

        async def stream():
            artifacts: List[Dict[str, str]] = []
            failed = False
            try:
                async for ev in run_team(body.task, roles, call, run_id=run_id,
                                         max_calls=body.max_calls,
                                         max_revisions=body.max_revisions):
                    yield _sse(ev)
                    if ev.get("type") == "role_done":
                        artifacts.append({"role": ev["role"], "text": ev["text"]})
                        with get_db_session() as db:
                            db.add(AgentTeamStep(id=f"step-{uuid.uuid4().hex[:8]}",
                                                 run_id=run_id, role=ev["role"],
                                                 output=ev["text"]))
                    elif ev.get("type") in ("role_failed", "error"):
                        failed = True
                        with get_db_session() as db:
                            row = db.query(AgentTeamRun).filter(AgentTeamRun.id == run_id).first()
                            if row:
                                row.status = "failed"
                                row.error = str(ev.get("message", ""))[:500]
                    elif ev.get("type") == "done":
                        with get_db_session() as db:
                            row = db.query(AgentTeamRun).filter(AgentTeamRun.id == run_id).first()
                            if row:
                                row.status = "done"
                                row.merged = ev.get("merged", "")
                    elif ev.get("type") == "budget":
                        # A7 — the cap is a stop reason, not a failure: the run
                        # still finishes with whatever the team produced.
                        logger.info("team run %s hit the call cap at %s/%s",
                                    run_id, ev.get("used"), ev.get("limit"))
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("team run failed")
                failed = True
                with get_db_session() as db:
                    row = db.query(AgentTeamRun).filter(AgentTeamRun.id == run_id).first()
                    if row:
                        row.status = "failed"
                        row.error = "The team failed unexpectedly."
                yield _sse({"type": "error", "message": "The team failed unexpectedly."})
            yield "data: [DONE]\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return router
