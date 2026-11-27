from enum import Enum


class RunStatus(str, Enum):
    PLANNING = "planning"
    AWAITING_PLAN_APPROVAL = "awaiting_plan_approval"
    EXECUTING = "executing"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    REJECTED = "rejected"


TERMINAL_RUN_STATUSES = {
    RunStatus.COMPLETED,
    RunStatus.FAILED,
    RunStatus.REJECTED,
}


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REJECTED = "rejected"
    SKIPPED = "skipped"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ApprovalKind(str, Enum):
    PLAN = "plan"
    TOOL = "tool"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class FaultPattern(str, Enum):
    TIMEOUT_ONCE = "timeout_once"
    ERROR_ONCE = "error_once"
    TIMEOUT_ALWAYS = "timeout_always"
    ERROR_ALWAYS = "error_always"


class AuditEvent(str, Enum):
    RUN_CREATED = "run.created"
    RUN_STARTED = "run.started"
    RUN_RECOVERED = "run.recovered"
    RUN_COMPLETED = "run.completed"
    RUN_FAILED = "run.failed"
    RUN_REJECTED = "run.rejected"

    PLAN_CREATED = "plan.created"
    PLAN_FAILED = "plan.failed"
    PLAN_APPROVAL_REQUESTED = "plan.approval_requested"
    PLAN_APPROVED = "plan.approved"
    PLAN_REJECTED = "plan.rejected"

    STEP_SUCCEEDED = "step.succeeded"
    STEP_FAILED = "step.failed"
    STEP_REJECTED = "step.rejected"

    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_GRANTED = "approval.granted"
    APPROVAL_REJECTED = "approval.rejected"

    PERMISSION_DENIED = "permission.denied"

    TOOL_STARTED = "tool.started"
    TOOL_SUCCEEDED = "tool.succeeded"
    TOOL_FAILED = "tool.failed"
    TOOL_RETRY = "tool.retry"
    TOOL_TIMEOUT = "tool.timeout"
    TOOL_FALLBACK = "tool.fallback"
    TOOL_IDEMPOTENT_REPLAY = "tool.idempotent_replay"

    REVIEW_PASSED = "review.passed"
    REVIEW_FAILED = "review.failed"

    MODEL_ROUTED = "model.routed"
    MODEL_FALLBACK = "model.fallback"
