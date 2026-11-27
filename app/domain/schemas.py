from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.domain.enums import (
    ApprovalKind,
    ApprovalStatus,
    FaultPattern,
    RiskLevel,
    RunStatus,
    StepStatus,
)


class PlanStep(BaseModel):
    id: str
    title: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    verify: dict[str, Any] = Field(default_factory=dict)
    status: StepStatus = StepStatus.PENDING
    attempts: int = 0
    result: dict[str, Any] | None = None
    error: str | None = None
    approval_id: str | None = None


class Plan(BaseModel):
    rationale: str
    steps: list[PlanStep] = Field(default_factory=list)


class RunCreate(BaseModel):
    goal: str = Field(min_length=5, max_length=2000)
    require_plan_approval: bool = False
    faults: dict[str, FaultPattern] = Field(default_factory=dict)


class ApprovalDecision(BaseModel):
    approved: bool
    note: str | None = Field(default=None, max_length=500)


class ApprovalView(BaseModel):
    id: str
    run_id: str
    kind: ApprovalKind
    step_id: str | None = None
    tool: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str
    status: ApprovalStatus
    requested_at: datetime
    decided_at: datetime | None = None
    decided_by: str | None = None
    decision_note: str | None = None


class RunSummary(BaseModel):
    id: str
    goal: str
    requester: str
    role: str
    status: RunStatus
    require_plan_approval: bool
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class RunView(BaseModel):
    id: str
    goal: str
    requester: str
    role: str
    status: RunStatus
    require_plan_approval: bool
    plan: Plan | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    pending_approval: ApprovalView | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class DecisionResponse(BaseModel):
    approval: ApprovalView
    run: RunView


class AuditEventView(BaseModel):
    id: str
    run_id: str
    seq: int
    event_type: str
    actor: str
    step_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    hash: str
    created_at: datetime


class AuditTrail(BaseModel):
    run_id: str
    chain_valid: bool
    events: list[AuditEventView]


class ToolView(BaseModel):
    name: str
    description: str
    scopes: list[str]
    risk: RiskLevel
    requires_approval: bool
    timeout_seconds: float
    max_attempts: int
    fallbacks: list[str]
    args_schema: dict[str, Any]


class LLMHealth(BaseModel):
    provider: str
    model: str
    timeout_seconds: float
    configured: bool


class HealthView(BaseModel):
    status: str
    database: str
    checkpoint: str
    redis: str
    llm: LLMHealth
