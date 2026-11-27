from __future__ import annotations

import re
from typing import Any

from app.domain.schemas import Plan, PlanStep

CUSTOMER_RE = re.compile(r"(?<![A-Za-z0-9])(C\d{3,8})(?![A-Za-z0-9])", re.IGNORECASE)
ORDER_RE = re.compile(r"(?<![A-Za-z0-9])(O\d{3,8})(?![A-Za-z0-9])", re.IGNORECASE)
SKU_RE = re.compile(r"(?<![A-Za-z0-9\-])(SKU-\d{3,8})(?![A-Za-z0-9\-])", re.IGNORECASE)
EMAIL_RE = re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+")

DEFAULT_RATIONALE = (
    "规则规划器根据实体（客户/订单/SKU）与动作意图（查询、退款、通知、工单、库存）"
    "拆解任务，并为每一步声明机器可验证断言。"
)


class PlanError(ValueError):
    pass


class RulePlanner:
    @staticmethod
    def extract(goal: str) -> dict[str, Any]:
        customer = CUSTOMER_RE.search(goal)
        order = ORDER_RE.search(goal)
        sku = SKU_RE.search(goal)
        email = EMAIL_RE.search(goal)
        return {
            "customer_id": customer.group(1).upper() if customer else None,
            "order_id": order.group(1).upper() if order else None,
            "sku": sku.group(1).upper() if sku else None,
            "email": email.group(0) if email else None,
            "wants_refund": any(
                keyword in goal for keyword in ("退款", "退单", "返还", "refund")
            ),
            "wants_notify": any(
                keyword in goal
                for keyword in (
                    "通知",
                    "告知",
                    "邮件",
                    "发送",
                    "提醒",
                    "notify",
                    "email",
                )
            ),
            "wants_ticket": any(
                keyword in goal for keyword in ("工单", "报障", "ticket")
            ),
            "wants_stock": any(keyword in goal for keyword in ("库存", "stock")),
        }

    @staticmethod
    def intents(data: dict[str, Any]) -> list[str]:
        intents = [
            name
            for name in ("wants_refund", "wants_notify", "wants_ticket", "wants_stock")
            if data.get(name)
        ]
        if data.get("customer_id") or data.get("order_id"):
            intents.append("lookup")
        return intents

    @classmethod
    def build(cls, goal: str) -> Plan:
        data = cls.extract(goal)
        customer_id = data["customer_id"]
        order_id = data["order_id"]
        sku = data["sku"]
        email = data["email"]
        wants_refund = data["wants_refund"]
        wants_notify = data["wants_notify"]
        wants_ticket = data["wants_ticket"]
        wants_stock = data["wants_stock"]

        steps: list[PlanStep] = []
        if customer_id:
            steps.append(
                PlanStep(
                    id="customer",
                    title=f"查询客户 {customer_id}",
                    tool="crm.lookup_customer",
                    args={"customer_id": customer_id},
                    verify={"required_keys": ["id", "email"]},
                )
            )
        if order_id:
            steps.append(
                PlanStep(
                    id="order",
                    title=f"查询订单 {order_id}",
                    tool="order.query_order",
                    args={"order_id": order_id},
                    verify={"required_keys": ["order_id", "status"]},
                )
            )
        if wants_refund:
            if not order_id:
                raise PlanError("退款流程需要提供订单号，例如 O1001")
            steps.append(
                PlanStep(
                    id="refund",
                    title=f"为订单 {order_id} 发起退款",
                    tool="billing.issue_refund",
                    args={
                        "order_id": order_id,
                        "reason": f"用户申请：{goal[:100]}",
                    },
                    verify={
                        "required_keys": ["refund_id", "status"],
                        "equals": {"status": "processed"},
                    },
                )
            )
        if wants_stock:
            if not sku:
                raise PlanError("库存查询需要提供 SKU 编号，例如 SKU-1001")
            steps.append(
                PlanStep(
                    id="stock",
                    title=f"查询库存 {sku}",
                    tool="inventory.check_stock",
                    args={"sku": sku},
                    verify={"required_keys": ["sku", "available"]},
                )
            )
        if wants_ticket:
            steps.append(
                PlanStep(
                    id="ticket",
                    title="创建客服工单",
                    tool="ticket.create_ticket",
                    args={
                        "title": goal[:60],
                        "description": goal,
                        "priority": "high" if "紧急" in goal else "medium",
                    },
                    verify={"required_keys": ["ticket_id", "status"]},
                )
            )
        if wants_notify:
            if customer_id:
                recipient: Any = "{{steps.customer.result.email}}"
            elif email:
                recipient = email
            else:
                raise PlanError("通知流程需要提供客户号（如 C001）或收件邮箱")
            if wants_refund and order_id:
                subject = f"订单 {order_id} 退款处理结果"
                body = (
                    f"您好，您的订单 {order_id} 退款已处理完成，"
                    "退款单号：{{steps.refund.result.refund_id}}。"
                )
            else:
                subject = "业务处理通知"
                body = f"您好，关于“{goal[:60]}”的处理已完成。"
            steps.append(
                PlanStep(
                    id="notify",
                    title="向客户发送处理通知",
                    tool="notification.send_email",
                    args={"to": recipient, "subject": subject, "body": body},
                    verify={
                        "required_keys": ["message_id", "status"],
                        "equals": {"status": "sent"},
                    },
                )
            )

        if not steps:
            raise PlanError(
                "未能识别可执行任务。请提供客户号（C001）、订单号（O1001）或 SKU（SKU-1001），"
                "并说明退款、通知、工单、库存等意图。"
            )
        return Plan(rationale=DEFAULT_RATIONALE, steps=steps)


def assess_complexity(goal: str, intents: list[str]) -> str:
    score = len(set(intents)) + (1 if len(goal) >= 60 else 0)
    if score >= 3:
        return "high"
    if score <= 1:
        return "low"
    return "normal"
