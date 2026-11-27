from __future__ import annotations

from typing import Any, TypedDict


class StepState(TypedDict, total=False):
    id: str
    title: str
    tool: str
    args: dict[str, Any]
    verify: dict[str, Any]
    status: str
    attempts: int
    result: dict[str, Any] | None
    error: str | None
    approval_id: str | None


class AgentState(TypedDict, total=False):
    run_id: str
    goal: str
    requester: str
    role: str
    require_plan_approval: bool
    faults: dict[str, str]
    plan_rationale: str
    steps: list[StepState]
    current_step_id: str | None
    review_notes: list[str]
    final_answer: str | None
    model_note: str | None
    status: str
    error: str | None
