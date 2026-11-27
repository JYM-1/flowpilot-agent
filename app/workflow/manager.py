from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from langgraph.types import Command

from app.config import Settings
from app.db.models import utcnow
from app.db.repositories import ApprovalRepository, AuditRepository, RunRepository
from app.domain.enums import AuditEvent, RunStatus
from app.infra.locks import LockUnavailable, RunLockManager
from app.workflow.state import AgentState

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = [
    RunStatus.PLANNING.value,
    RunStatus.EXECUTING.value,
    RunStatus.AWAITING_APPROVAL.value,
    RunStatus.AWAITING_PLAN_APPROVAL.value,
]

TERMINAL_VALUES = {
    RunStatus.COMPLETED.value,
    RunStatus.FAILED.value,
    RunStatus.REJECTED.value,
}


class RunBusyError(RuntimeError):
    pass


class RunManager:
    def __init__(
        self,
        *,
        graph: Any,
        runs: RunRepository,
        approvals: ApprovalRepository,
        audit: AuditRepository,
        locks: RunLockManager,
        settings: Settings,
    ) -> None:
        self.graph = graph
        self.runs = runs
        self.approvals = approvals
        self.audit = audit
        self.locks = locks
        self.settings = settings
        self._tasks: dict[str, asyncio.Task[Any]] = {}

    def _config(self, run_id: str) -> dict[str, Any]:
        return {
            "configurable": {"thread_id": run_id},
            "recursion_limit": 100,
        }

    async def start_run(self, run_id: str, initial_state: AgentState) -> None:
        self._spawn(run_id, initial_state)

    async def resume_run(self, run_id: str, decision: dict[str, Any]) -> None:
        self._spawn(run_id, Command(resume=decision))

    def _spawn(self, run_id: str, graph_input: Any) -> None:
        existing = self._tasks.get(run_id)
        if existing is not None and not existing.done():
            raise RunBusyError(f"运行 {run_id} 正在执行中")

        task = asyncio.create_task(
            self._drive(run_id, graph_input), name=f"flowpilot-run-{run_id}"
        )
        self._tasks[run_id] = task

        def cleanup(finished: asyncio.Task[Any]) -> None:
            if self._tasks.get(run_id) is finished:
                self._tasks.pop(run_id, None)

        task.add_done_callback(cleanup)

    async def _drive(self, run_id: str, graph_input: Any) -> None:
        config = self._config(run_id)
        try:
            async with self.locks.acquire(run_id):
                try:
                    await self.graph.ainvoke(graph_input, config)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.exception("运行 %s 的工作流异常", run_id)
                    await self.audit.append(
                        run_id,
                        AuditEvent.RUN_FAILED,
                        actor="system",
                        payload={"error": f"工作流异常: {exc}"},
                    )
                    await self.runs.update_snapshot(
                        run_id,
                        status=RunStatus.FAILED.value,
                        plan=None,
                        result=None,
                        error=f"工作流异常: {exc}",
                        completed_at=utcnow(),
                    )
                    return
                snapshot = await self.graph.aget_state(config)
                await self._persist_snapshot(run_id, snapshot)
        except LockUnavailable as exc:
            logger.warning("运行 %s 未取得锁: %s", run_id, exc)

    @staticmethod
    def _interrupt_values(snapshot: Any) -> list[dict[str, Any]]:
        values: list[dict[str, Any]] = []
        for task in getattr(snapshot, "tasks", ()) or ():
            for item in getattr(task, "interrupts", ()) or ():
                value = getattr(item, "value", None)
                if isinstance(value, dict):
                    values.append(value)
        return values

    async def _persist_snapshot(self, run_id: str, snapshot: Any) -> None:
        values = dict(getattr(snapshot, "values", None) or {})
        interrupts = self._interrupt_values(snapshot)
        steps = list(values.get("steps") or [])
        plan = (
            {
                "rationale": values.get("plan_rationale", ""),
                "steps": steps,
            }
            if steps
            else None
        )
        internal_status = str(values.get("status") or RunStatus.PLANNING.value)

        if interrupts:
            kinds = {item.get("type") for item in interrupts}
            status = (
                RunStatus.AWAITING_PLAN_APPROVAL.value
                if "plan_approval" in kinds
                else RunStatus.AWAITING_APPROVAL.value
            )
        elif internal_status in TERMINAL_VALUES:
            status = internal_status
        elif steps:
            status = RunStatus.EXECUTING.value
        else:
            status = RunStatus.PLANNING.value

        old = await self.runs.get(run_id)
        previous_status = old.status if old is not None else None

        result: dict[str, Any] | None = None
        error = values.get("error")
        completed_at: datetime | None = None
        if status == RunStatus.COMPLETED.value:
            result = {
                "summary": values.get("final_answer") or "",
                "model_note": values.get("model_note"),
                "steps": steps,
            }
            error = None
            completed_at = utcnow()
        elif status in (RunStatus.FAILED.value, RunStatus.REJECTED.value):
            error = error or "工作流执行失败"
            completed_at = utcnow()

        if previous_status not in TERMINAL_VALUES:
            if status == RunStatus.COMPLETED.value:
                await self.audit.append(
                    run_id,
                    AuditEvent.RUN_COMPLETED,
                    actor="agent",
                    payload={
                        "summary": values.get("final_answer") or "",
                        "steps": len(steps),
                    },
                )
            elif status == RunStatus.FAILED.value:
                await self.audit.append(
                    run_id,
                    AuditEvent.RUN_FAILED,
                    actor="agent",
                    payload={"error": error},
                )
            elif status == RunStatus.REJECTED.value:
                await self.audit.append(
                    run_id,
                    AuditEvent.RUN_REJECTED,
                    actor="agent",
                    payload={"error": error},
                )

        await self.runs.update_snapshot(
            run_id,
            status=status,
            plan=plan,
            result=result,
            error=error,
            completed_at=completed_at,
        )

    async def peek(self, run_id: str) -> dict[str, Any] | None:
        try:
            snapshot = await self.graph.aget_state(self._config(run_id))
        except Exception:  # noqa: BLE001 - live view is best effort
            return None
        return dict(getattr(snapshot, "values", None) or {})

    @staticmethod
    def initial_state(run: Any) -> AgentState:
        return {
            "run_id": run.id,
            "goal": run.goal,
            "requester": run.requester,
            "role": run.role,
            "require_plan_approval": run.require_plan_approval,
            "faults": dict(run.faults or {}),
            "steps": [],
            "review_notes": [],
            "status": "planning",
        }

    async def recover_pending_runs(self) -> None:
        runs = await self.runs.list_by_statuses(ACTIVE_STATUSES)
        for run in runs:
            try:
                snapshot = await self.graph.aget_state(self._config(run.id))
            except Exception:  # noqa: BLE001
                snapshot = None

            interrupts = (
                self._interrupt_values(snapshot) if snapshot is not None else []
            )
            if interrupts:
                approval_id = next(
                    (
                        item.get("approval_id")
                        for item in interrupts
                        if item.get("approval_id")
                    ),
                    None,
                )
                approval = (
                    await self.approvals.get(approval_id)
                    if approval_id is not None
                    else None
                )
                if approval is not None and approval.status == "pending":
                    await self._persist_snapshot(run.id, snapshot)
                    await self.audit.append(
                        run.id,
                        AuditEvent.RUN_RECOVERED,
                        actor="system",
                        payload={
                            "previous_status": run.status,
                            "action": "await_approval",
                            "approval_id": approval.id,
                        },
                    )
                    continue
                if approval is not None and approval.status in ("approved", "rejected"):
                    await self.audit.append(
                        run.id,
                        AuditEvent.RUN_RECOVERED,
                        actor="system",
                        payload={
                            "previous_status": run.status,
                            "action": "resume_decided_approval",
                            "approval_id": approval.id,
                        },
                    )
                    await self.runs.set_status(run.id, RunStatus.EXECUTING.value)
                    try:
                        self._spawn(
                            run.id,
                            Command(
                                resume={
                                    "approved": approval.status == "approved",
                                    "decided_by": approval.decided_by or "system",
                                    "note": approval.decision_note,
                                }
                            ),
                        )
                    except RunBusyError:
                        logger.warning("恢复运行时任务已存在: %s", run.id)
                    continue
                await self._persist_snapshot(run.id, snapshot)
                continue

            has_checkpoint = bool(
                snapshot is not None
                and (
                    getattr(snapshot, "values", None) or getattr(snapshot, "next", None)
                )
            )
            if not has_checkpoint:
                if run.status in (
                    RunStatus.AWAITING_APPROVAL.value,
                    RunStatus.AWAITING_PLAN_APPROVAL.value,
                ):
                    logger.warning(
                        "运行 %s 等待审批但缺少 checkpoint，无法自动恢复", run.id
                    )
                    await self.audit.append(
                        run.id,
                        AuditEvent.RUN_RECOVERED,
                        actor="system",
                        payload={
                            "previous_status": run.status,
                            "action": "checkpoint_missing",
                        },
                    )
                    continue
                await self.audit.append(
                    run.id,
                    AuditEvent.RUN_RECOVERED,
                    actor="system",
                    payload={"previous_status": run.status, "action": "restart"},
                )
                try:
                    self._spawn(run.id, self.initial_state(run))
                except RunBusyError:
                    logger.warning("恢复运行时任务已存在: %s", run.id)
                continue

            next_tasks = getattr(snapshot, "next", ()) or ()
            values = dict(getattr(snapshot, "values", None) or {})
            await self.audit.append(
                run.id,
                AuditEvent.RUN_RECOVERED,
                actor="system",
                payload={"previous_status": run.status, "action": "continue"},
            )
            if not next_tasks or values.get("status") in TERMINAL_VALUES:
                await self._persist_snapshot(run.id, snapshot)
                continue
            try:
                self._spawn(run.id, None)
            except RunBusyError:
                logger.warning("恢复运行时任务已存在: %s", run.id)

    async def shutdown(self) -> None:
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
