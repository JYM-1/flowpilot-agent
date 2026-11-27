from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import ValidationError

from app.api.deps import actor_from_request
from app.auth.permissions import Actor, can_decide
from app.db.models import Approval, Run
from app.domain.enums import (
    ApprovalStatus,
    AuditEvent,
    RunStatus,
)
from app.domain.schemas import (
    ApprovalDecision,
    ApprovalView,
    AuditEventView,
    AuditTrail,
    DecisionResponse,
    HealthView,
    LLMHealth,
    Plan,
    RunCreate,
    RunSummary,
    RunView,
    ToolView,
)
from app.workflow.manager import RunBusyError

router = APIRouter(prefix="/api/v1")

ActorDep = Annotated[Actor, Depends(actor_from_request)]


def _approval_view(approval: Approval) -> ApprovalView:
    return ApprovalView(
        id=approval.id,
        run_id=approval.run_id,
        kind=approval.kind,
        step_id=approval.step_id,
        tool=approval.tool,
        args=approval.args or {},
        reason=approval.reason,
        status=approval.status,
        requested_at=approval.requested_at,
        decided_at=approval.decided_at,
        decided_by=approval.decided_by,
        decision_note=approval.decision_note,
    )


def _live_plan(run: Run, live: dict[str, Any] | None) -> Plan | None:
    steps: list[dict[str, Any]] | None = None
    rationale = ""
    if live is not None:
        steps = live.get("steps")
        rationale = str(live.get("plan_rationale") or "")
    if not steps and run.plan:
        steps = run.plan.get("steps")
        rationale = str(run.plan.get("rationale") or "")
    if not steps:
        return None
    try:
        return Plan.model_validate({"rationale": rationale, "steps": steps})
    except ValidationError:
        return None


def _run_view(
    run: Run,
    *,
    live: dict[str, Any] | None = None,
    pending: Approval | None = None,
) -> RunView:
    return RunView(
        id=run.id,
        goal=run.goal,
        requester=run.requester,
        role=run.role,
        status=run.status,
        require_plan_approval=run.require_plan_approval,
        plan=_live_plan(run, live),
        result=run.result,
        error=run.error,
        pending_approval=_approval_view(pending) if pending else None,
        created_at=run.created_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
    )


def _run_summary(run: Run) -> RunSummary:
    return RunSummary(
        id=run.id,
        goal=run.goal,
        requester=run.requester,
        role=run.role,
        status=run.status,
        require_plan_approval=run.require_plan_approval,
        created_at=run.created_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
    )


@router.post("/runs", response_model=RunView, status_code=status.HTTP_201_CREATED)
async def create_run(
    payload: RunCreate,
    request: Request,
    actor: ActorDep,
) -> RunView:
    runtime = request.app.state
    settings = runtime.settings
    goal = payload.goal.strip()
    if len(goal) > settings.max_goal_length:
        raise HTTPException(
            status_code=422,
            detail=f"目标描述不能超过 {settings.max_goal_length} 字符",
        )
    unknown_tools = sorted(
        tool for tool in payload.faults if not runtime.registry.has(tool)
    )
    if unknown_tools:
        raise HTTPException(
            status_code=400,
            detail=f"故障注入包含未注册工具: {', '.join(unknown_tools)}",
        )
    faults = {tool: pattern.value for tool, pattern in payload.faults.items()}
    run = await runtime.runs.create(
        goal=goal,
        requester=actor.user_id,
        role=actor.role,
        require_plan_approval=payload.require_plan_approval,
        faults=faults,
    )
    await runtime.audit.append(
        run.id,
        AuditEvent.RUN_CREATED,
        actor=actor.user_id,
        payload={
            "goal": goal,
            "role": actor.role,
            "require_plan_approval": payload.require_plan_approval,
            "faults": faults,
        },
    )
    await runtime.manager.start_run(
        run.id,
        {
            "run_id": run.id,
            "goal": goal,
            "requester": actor.user_id,
            "role": actor.role,
            "require_plan_approval": payload.require_plan_approval,
            "faults": faults,
            "steps": [],
            "review_notes": [],
            "status": RunStatus.PLANNING.value,
        },
    )
    refreshed = await runtime.runs.get(run.id) or run
    return _run_view(refreshed)


@router.get("/runs", response_model=list[RunSummary])
async def list_runs(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[RunSummary]:
    runs = await request.app.state.runs.list_recent(limit=limit)
    return [_run_summary(run) for run in runs]


@router.get("/runs/{run_id}", response_model=RunView)
async def get_run(run_id: str, request: Request) -> RunView:
    runtime = request.app.state
    run = await runtime.runs.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行不存在")
    live = await runtime.manager.peek(run_id)
    pending = await runtime.approvals.pending_for_run(run_id)
    return _run_view(run, live=live, pending=pending)


@router.get("/runs/{run_id}/audit", response_model=AuditTrail)
async def get_audit(run_id: str, request: Request) -> AuditTrail:
    runtime = request.app.state
    run = await runtime.runs.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行不存在")
    events = await runtime.audit.list_for_run(run_id)
    return AuditTrail(
        run_id=run_id,
        chain_valid=runtime.audit.verify_chain(events),
        events=[
            AuditEventView(
                id=event.id,
                run_id=event.run_id,
                seq=event.seq,
                event_type=event.event_type,
                actor=event.actor,
                step_id=event.step_id,
                payload=event.payload or {},
                prev_hash=event.prev_hash,
                hash=event.hash,
                created_at=event.created_at,
            )
            for event in events
        ],
    )


@router.get("/approvals", response_model=list[ApprovalView])
async def list_approvals(
    request: Request,
    approval_status: Annotated[ApprovalStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[ApprovalView]:
    rows = await request.app.state.approvals.list(
        status=approval_status.value if approval_status else None,
        limit=limit,
    )
    return [_approval_view(row) for row in rows]


@router.post(
    "/runs/{run_id}/approvals/{approval_id}/decision",
    response_model=DecisionResponse,
)
async def decide_approval(
    run_id: str,
    approval_id: str,
    payload: ApprovalDecision,
    request: Request,
    actor: ActorDep,
) -> DecisionResponse:
    runtime = request.app.state
    if not can_decide(actor.role):
        raise HTTPException(
            status_code=403, detail="只有 approver 或 admin 角色可以审批"
        )
    run = await runtime.runs.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行不存在")
    approval = await runtime.approvals.get(approval_id)
    if approval is None or approval.run_id != run_id:
        raise HTTPException(status_code=404, detail="审批请求不存在")
    if approval.status != ApprovalStatus.PENDING.value:
        raise HTTPException(status_code=409, detail="该审批已处理")

    expected_status = (
        RunStatus.AWAITING_PLAN_APPROVAL.value
        if approval.kind == "plan"
        else RunStatus.AWAITING_APPROVAL.value
    )
    if run.status != expected_status:
        raise HTTPException(
            status_code=409,
            detail=f"运行当前状态为 {run.status}，不可审批",
        )

    approval, changed = await runtime.approvals.decide(
        approval_id,
        approved=payload.approved,
        decided_by=actor.user_id,
        note=payload.note,
    )
    if approval is None:
        raise HTTPException(status_code=404, detail="审批请求不存在")
    if not changed:
        raise HTTPException(status_code=409, detail="该审批已被其他审批人处理")

    event = (
        AuditEvent.APPROVAL_GRANTED
        if payload.approved
        else AuditEvent.APPROVAL_REJECTED
    )
    await runtime.audit.append(
        run_id,
        event,
        actor=actor.user_id,
        step_id=approval.step_id,
        payload={
            "approval_id": approval.id,
            "kind": approval.kind,
            "tool": approval.tool,
            "note": payload.note,
        },
    )
    await runtime.runs.set_status(run_id, RunStatus.EXECUTING.value)
    try:
        await runtime.manager.resume_run(
            run_id,
            {
                "approved": payload.approved,
                "decided_by": actor.user_id,
                "note": payload.note,
            },
        )
    except RunBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    refreshed = await runtime.runs.get(run_id) or run
    pending = await runtime.approvals.pending_for_run(run_id)
    return DecisionResponse(
        approval=_approval_view(approval),
        run=_run_view(refreshed, pending=pending),
    )


@router.get("/tools", response_model=list[ToolView])
async def list_tools(
    request: Request,
    include_internal: bool = False,
) -> list[ToolView]:
    registry = request.app.state.registry
    return [
        ToolView(
            name=spec.name,
            description=spec.description,
            scopes=list(spec.scopes),
            risk=spec.risk,
            requires_approval=spec.requires_approval,
            timeout_seconds=spec.timeout_seconds,
            max_attempts=spec.max_attempts,
            fallbacks=list(spec.fallbacks),
            args_schema=spec.args_schema,
        )
        for spec in registry.all(include_internal=include_internal)
    ]


@router.get("/healthz", response_model=HealthView)
async def health(request: Request) -> HealthView:
    runtime = request.app.state
    settings = runtime.settings
    database_ok = await runtime.db.health()
    route = runtime.model_router.decide("plan", "normal")
    configured = (
        settings.llm_mode == "mock"
        or (settings.llm_mode == "anthropic" and bool(settings.anthropic_api_key))
        or (settings.llm_mode == "openai" and bool(settings.openai_api_key))
    )
    return HealthView(
        status="ok" if database_ok else "degraded",
        database="ok" if database_ok else "error",
        checkpoint=runtime.checkpoint_backend,
        redis=runtime.locks.status(),
        llm=LLMHealth(
            provider=route.provider,
            model=route.model,
            timeout_seconds=settings.llm_timeout_seconds,
            configured=configured,
        ),
    )
