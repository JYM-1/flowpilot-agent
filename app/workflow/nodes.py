from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from langgraph.types import interrupt

from app.config import Settings
from app.db.repositories import ApprovalRepository, AuditRepository
from app.domain.enums import (
    ApprovalKind,
    AuditEvent,
    RiskLevel,
    StepStatus,
)
from app.llm.router import ModelRouter
from app.tools.base import (
    ToolContext,
    ToolError,
    ToolExecutionFailed,
    ToolLookupError,
    ToolPermissionError,
    ToolRegistry,
)
from app.tools.dispatcher import ToolDispatcher
from app.workflow.planning import (
    PlanError,
    RulePlanner,
    assess_complexity,
)
from app.workflow.refs import ReferenceResolutionError, resolve_args
from app.workflow.state import AgentState, StepState


@dataclass
class WorkflowDeps:
    settings: Settings
    registry: ToolRegistry
    dispatcher: ToolDispatcher
    approvals: ApprovalRepository
    audit: AuditRepository
    router: ModelRouter


class WorkflowNodes:
    def __init__(self, deps: WorkflowDeps) -> None:
        self.deps = deps

    async def _emit(
        self,
        run_id: str,
        event: AuditEvent,
        payload: dict[str, Any] | None = None,
        *,
        step_id: str | None = None,
        actor: str = "agent",
    ) -> None:
        await self.deps.audit.append(
            run_id, event, actor=actor, payload=payload, step_id=step_id
        )

    def _model_emitter(self, run_id: str):
        async def emit(event: str, payload: dict[str, Any]) -> None:
            await self.deps.audit.append(run_id, event, actor="agent", payload=payload)

        return emit

    async def planner(self, state: AgentState) -> dict[str, Any]:
        run_id = state["run_id"]
        goal = state["goal"]
        if state.get("steps"):
            return {}

        data = RulePlanner.extract(goal)
        intents = RulePlanner.intents(data)
        complexity = assess_complexity(goal, intents)
        tool_catalog = "\n".join(
            f"- {spec.name}: {spec.description}（风险 {spec.risk.value}）"
            for spec in self.deps.registry.all()
        )
        response = await self.deps.router.complete(
            "plan",
            [
                {
                    "role": "system",
                    "content": (
                        "你是业务流程规划器。根据目标与可用工具给出简短的规划说明，"
                        "不要编造工具，不要输出敏感信息。"
                    ),
                },
                {
                    "role": "user",
                    "content": f"目标：{goal}\n可用工具：\n{tool_catalog}",
                },
            ],
            complexity=complexity,
            emit=self._model_emitter(run_id),
        )

        try:
            plan = RulePlanner.build(goal)
        except PlanError as exc:
            await self._emit(
                run_id,
                AuditEvent.PLAN_FAILED,
                {"goal": goal, "error": str(exc)},
            )
            return {"status": "failed", "error": str(exc)}

        rationale = response.content.strip() or plan.rationale
        steps = [step.model_dump(mode="json") for step in plan.steps]
        await self._emit(
            run_id,
            AuditEvent.PLAN_CREATED,
            {
                "rationale": rationale,
                "complexity": complexity,
                "steps": [
                    {"id": step["id"], "tool": step["tool"], "title": step["title"]}
                    for step in steps
                ],
            },
        )
        return {
            "plan_rationale": rationale,
            "steps": steps,
            "review_notes": [],
            "status": "executing",
            "error": None,
        }

    async def plan_gate(self, state: AgentState) -> dict[str, Any]:
        run_id = state["run_id"]
        if not state.get("require_plan_approval"):
            await self._emit(run_id, AuditEvent.PLAN_APPROVED, {"mode": "auto"})
            return {}

        steps = state.get("steps", [])
        approval, created = await self.deps.approvals.get_or_create(
            run_id=run_id,
            kind=ApprovalKind.PLAN.value,
            step_id="plan",
            tool=None,
            args={
                "goal": state["goal"],
                "steps": [
                    {"id": step["id"], "title": step["title"], "tool": step["tool"]}
                    for step in steps
                ],
            },
            reason="执行计划需要人工确认",
        )
        if created:
            await self._emit(
                run_id,
                AuditEvent.PLAN_APPROVAL_REQUESTED,
                {"approval_id": approval.id, "steps": len(steps)},
                step_id="plan",
            )

        decision = interrupt(
            {
                "type": "plan_approval",
                "run_id": run_id,
                "approval_id": approval.id,
                "goal": state["goal"],
                "steps": steps,
            }
        )
        if not isinstance(decision, dict) or not decision.get("approved"):
            await self._emit(
                run_id,
                AuditEvent.PLAN_REJECTED,
                {
                    "approval_id": approval.id,
                    "note": (decision or {}).get("note")
                    if isinstance(decision, dict)
                    else None,
                },
                step_id="plan",
                actor=str((decision or {}).get("decided_by", "approver"))
                if isinstance(decision, dict)
                else "approver",
            )
            return {"status": "rejected", "error": "计划被审批人驳回"}

        await self._emit(
            run_id,
            AuditEvent.PLAN_APPROVED,
            {"approval_id": approval.id, "mode": "human"},
            step_id="plan",
            actor=str(decision.get("decided_by", "approver")),
        )
        return {"status": "executing"}

    async def executor(self, state: AgentState) -> dict[str, Any]:
        run_id = state["run_id"]
        steps: list[StepState] = [dict(step) for step in state.get("steps", [])]
        step = next(
            (
                item
                for item in steps
                if item.get("status", StepStatus.PENDING.value) == "pending"
            ),
            None,
        )
        if step is None:
            return {}

        step_id = step["id"]
        tool_name = step["tool"]
        try:
            spec = self.deps.registry.get(tool_name)
        except ToolLookupError as exc:
            step.update(status="failed", error=str(exc))
            await self._emit(
                run_id, AuditEvent.STEP_FAILED, {"error": str(exc)}, step_id=step_id
            )
            return {"steps": steps, "current_step_id": step_id}

        try:
            args = resolve_args(step.get("args", {}), steps)
        except ReferenceResolutionError as exc:
            step.update(status="failed", error=str(exc))
            await self._emit(
                run_id,
                AuditEvent.STEP_FAILED,
                {"error": str(exc), "reason": "argument_resolution"},
                step_id=step_id,
            )
            return {"steps": steps, "current_step_id": step_id}

        async def emit_fn(
            event_type: str, payload: dict[str, Any], sid: str | None
        ) -> None:
            await self.deps.audit.append(
                run_id, event_type, actor="agent", payload=payload, step_id=sid
            )

        ctx = ToolContext(
            run_id=run_id,
            step_id=step_id,
            actor_id=state.get("requester", "unknown"),
            role=state.get("role", "operator"),
            faults=state.get("faults", {}),
            latency_ms=self.deps.settings.tool_latency_ms,
            emit_fn=emit_fn,
        )

        try:
            await self.deps.dispatcher.authorize(spec, ctx)
        except ToolPermissionError as exc:
            step.update(status="failed", error=str(exc))
            await self._emit(
                run_id,
                AuditEvent.STEP_FAILED,
                {"error": str(exc), "reason": "permission"},
                step_id=step_id,
            )
            return {"steps": steps, "current_step_id": step_id}

        if spec.requires_approval and self.deps.settings.require_high_risk_approval:
            approval, created = await self.deps.approvals.get_or_create(
                run_id=run_id,
                kind=ApprovalKind.TOOL.value,
                step_id=step_id,
                tool=spec.name,
                args=args,
                reason=f"高风险工具 {spec.name} 需要人工确认",
            )
            if created:
                await self._emit(
                    run_id,
                    AuditEvent.APPROVAL_REQUESTED,
                    {
                        "approval_id": approval.id,
                        "tool": spec.name,
                        "risk": spec.risk.value,
                        "args": args,
                    },
                    step_id=step_id,
                )
            decision = interrupt(
                {
                    "type": "tool_approval",
                    "run_id": run_id,
                    "approval_id": approval.id,
                    "step_id": step_id,
                    "tool": spec.name,
                    "risk": spec.risk.value,
                    "args": args,
                    "reason": approval.reason,
                }
            )
            if not isinstance(decision, dict) or not decision.get("approved"):
                step.update(
                    status="rejected",
                    error="人工审批拒绝",
                    approval_id=approval.id,
                )
                await self._emit(
                    run_id,
                    AuditEvent.STEP_REJECTED,
                    {
                        "approval_id": approval.id,
                        "tool": spec.name,
                        "note": (decision or {}).get("note")
                        if isinstance(decision, dict)
                        else None,
                    },
                    step_id=step_id,
                )
                return {"steps": steps, "current_step_id": step_id}
            step["approval_id"] = approval.id

        try:
            outcome = await self.deps.dispatcher.execute(
                spec=spec, args=args, ctx=ctx, authorize=False
            )
        except ToolExecutionFailed as exc:
            step.update(
                status="failed",
                error=str(exc),
                attempts=exc.attempts,
            )
            await self._emit(
                run_id,
                AuditEvent.STEP_FAILED,
                {"tool": spec.name, "error": str(exc), "attempts": exc.attempts},
                step_id=step_id,
            )
            return {"steps": steps, "current_step_id": step_id}
        except ToolError as exc:
            step.update(status="failed", error=str(exc))
            await self._emit(
                run_id,
                AuditEvent.STEP_FAILED,
                {"tool": spec.name, "error": str(exc)},
                step_id=step_id,
            )
            return {"steps": steps, "current_step_id": step_id}

        step.update(
            status="succeeded",
            result=outcome.result,
            attempts=outcome.attempts,
            error=None,
        )
        await self._emit(
            run_id,
            AuditEvent.STEP_SUCCEEDED,
            {
                "tool": spec.name,
                "attempts": outcome.attempts,
                "fallback_used": outcome.fallback_used,
                "replayed": outcome.replayed,
            },
            step_id=step_id,
        )
        return {
            "steps": steps,
            "current_step_id": step_id,
            "status": "executing",
        }

    @staticmethod
    def _verify(step: StepState) -> list[str]:
        result = step.get("result")
        if not isinstance(result, dict):
            return ["步骤没有返回结果对象"]
        problems: list[str] = []
        verify = step.get("verify") or {}
        for key in verify.get("required_keys", []):
            if key not in result or result[key] is None:
                problems.append(f"缺少字段 {key}")
        for key, expected in (verify.get("equals") or {}).items():
            if result.get(key) != expected:
                problems.append(
                    f"字段 {key} 期望 {expected!r}，实际 {result.get(key)!r}"
                )
        return problems

    async def reviewer(self, state: AgentState) -> dict[str, Any]:
        run_id = state["run_id"]
        steps: list[StepState] = [dict(step) for step in state.get("steps", [])]
        current_id = state.get("current_step_id")
        step = next((item for item in steps if item["id"] == current_id), None)
        if step is None:
            return {}

        notes = list(state.get("review_notes", []))
        status_value = step.get("status")
        new_status = state.get("status", "executing")
        error = state.get("error")

        if status_value == "succeeded":
            problems = self._verify(step)
            try:
                spec = self.deps.registry.get(step["tool"])
                complexity = "high" if spec.risk == RiskLevel.HIGH else "normal"
            except ToolError:
                complexity = "normal"
            response = await self.deps.router.complete(
                "review",
                [
                    {
                        "role": "system",
                        "content": (
                            "你是步骤审核器。根据步骤断言核对执行结果，"
                            "返回一句简短审核意见。"
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"步骤：{step.get('title')}\n工具：{step.get('tool')}\n"
                            f"断言：{step.get('verify')}\n结果：{step.get('result')}"
                        ),
                    },
                ],
                complexity=complexity,
                emit=self._model_emitter(run_id),
            )
            notes.append(f"{step['id']}: {response.content.strip()}")
            if problems:
                step.update(
                    status="failed",
                    error="审核未通过：" + "；".join(problems),
                )
                new_status = "failed"
                error = step["error"]
                await self._emit(
                    run_id,
                    AuditEvent.REVIEW_FAILED,
                    {"step_id": step["id"], "problems": problems},
                    step_id=step["id"],
                )
            else:
                await self._emit(
                    run_id,
                    AuditEvent.REVIEW_PASSED,
                    {"step_id": step["id"], "tool": step["tool"]},
                    step_id=step["id"],
                )
        elif status_value == "rejected":
            new_status = "rejected"
            error = step.get("error") or "步骤被人工拒绝"
            await self._emit(
                run_id,
                AuditEvent.REVIEW_FAILED,
                {"step_id": step["id"], "reason": "rejected"},
                step_id=step["id"],
            )
        elif status_value == "failed":
            new_status = "failed"
            error = step.get("error") or "步骤执行失败"
            await self._emit(
                run_id,
                AuditEvent.REVIEW_FAILED,
                {"step_id": step["id"], "reason": "failed"},
                step_id=step["id"],
            )

        return {
            "steps": steps,
            "review_notes": notes[-20:],
            "status": new_status,
            "error": error,
        }

    @staticmethod
    def _describe_step(step: StepState) -> str:
        result = step.get("result") or {}
        tool = step.get("tool", "")
        if tool == "billing.issue_refund":
            return (
                f"退款 {result.get('refund_id')} 已处理"
                f"（订单 {result.get('order_id')}，金额 {result.get('amount')}）"
            )
        if tool == "notification.send_email":
            return f"通知邮件已发送至 {result.get('to')}（{result.get('message_id')}）"
        if tool == "crm.lookup_customer":
            return f"客户 {result.get('name')}（{result.get('id')}）信息已核实"
        if tool == "order.query_order":
            return f"订单 {result.get('order_id')} 状态为 {result.get('status')}"
        if tool == "ticket.create_ticket":
            return f"工单 {result.get('ticket_id')} 已创建"
        if tool == "inventory.check_stock":
            return f"SKU {result.get('sku')} 可用库存 {result.get('available')}"
        return str(step.get("title", step.get("id", "")))

    async def finalize(self, state: AgentState) -> dict[str, Any]:
        run_id = state["run_id"]
        steps: list[StepState] = list(state.get("steps", []))
        succeeded = [step for step in steps if step.get("status") == "succeeded"]
        parts = [self._describe_step(step) for step in succeeded]
        summary = (
            "流程执行完成：" + "；".join(parts) + "。" if parts else "流程执行完成。"
        )
        response = await self.deps.router.complete(
            "summary",
            [
                {
                    "role": "system",
                    "content": "你是执行摘要生成器。根据步骤事实生成一句话中文摘要。",
                },
                {
                    "role": "user",
                    "content": f"目标：{state['goal']}\n事实：{summary}",
                },
            ],
            complexity="low",
            emit=self._model_emitter(run_id),
        )
        return {
            "steps": steps,
            "status": "completed",
            "final_answer": summary,
            "model_note": response.content.strip(),
        }

    @staticmethod
    def route_after_planner(state: AgentState) -> str:
        return "stop" if state.get("status") == "failed" else "run"

    @staticmethod
    def route_after_plan_gate(state: AgentState) -> str:
        return "stop" if state.get("status") in ("failed", "rejected") else "run"

    @staticmethod
    def route_after_review(state: AgentState) -> str:
        if state.get("status") in ("failed", "rejected"):
            return "stop"
        steps = state.get("steps", [])
        if steps and all(step.get("status") == "succeeded" for step in steps):
            return "finalize"
        return "continue"
