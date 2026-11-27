from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from app.config import Settings
from app.domain.enums import RiskLevel
from app.tools.base import (
    PermanentToolError,
    ToolContext,
    ToolRegistry,
    ToolSpec,
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


class DemoBackend:
    """In-memory stand-in for CRM, order, billing, email and ticket systems."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.reset()

    def reset(self) -> None:
        self.customers: dict[str, dict[str, Any]] = {
            "C001": {
                "id": "C001",
                "name": "张伟",
                "email": "zhang.wei@example.com",
                "tier": "gold",
                "phone": "138****1234",
            },
            "C002": {
                "id": "C002",
                "name": "李娜",
                "email": "li.na@example.com",
                "tier": "silver",
                "phone": "139****5678",
            },
        }
        self.orders: dict[str, dict[str, Any]] = {
            "O1001": {
                "order_id": "O1001",
                "customer_id": "C001",
                "amount": 1299.0,
                "currency": "CNY",
                "status": "paid",
                "items": ["智能音箱 Pro"],
                "created_at": "2026-03-02T10:00:00+00:00",
            },
            "O1002": {
                "order_id": "O1002",
                "customer_id": "C002",
                "amount": 88.5,
                "currency": "CNY",
                "status": "shipped",
                "items": ["Type-C 数据线"],
                "created_at": "2026-03-05T14:20:00+00:00",
            },
        }
        self.refunds: dict[str, dict[str, Any]] = {}
        self.emails: list[dict[str, Any]] = []
        self.tickets: dict[str, dict[str, Any]] = {}
        self.stock: dict[str, int] = {"SKU-1001": 42, "SKU-2002": 0}


backend = DemoBackend()


async def _lookup_customer(
    args: dict[str, Any], ctx: ToolContext, *, source: str
) -> dict[str, Any]:
    await ctx.simulate_latency()
    customer_id = str(args["customer_id"]).strip().upper()
    async with backend.lock:
        customer = backend.customers.get(customer_id)
    if customer is None:
        raise PermanentToolError(f"客户不存在: {customer_id}")
    return {"found": True, **customer, "source": source}


async def lookup_customer(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    return await _lookup_customer(args, ctx, source="crm-primary")


async def lookup_customer_replica(
    args: dict[str, Any], ctx: ToolContext
) -> dict[str, Any]:
    return await _lookup_customer(args, ctx, source="crm-replica")


async def _query_order(
    args: dict[str, Any], ctx: ToolContext, *, source: str
) -> dict[str, Any]:
    await ctx.simulate_latency()
    order_id = str(args["order_id"]).strip().upper()
    async with backend.lock:
        order = backend.orders.get(order_id)
    if order is None:
        raise PermanentToolError(f"订单不存在: {order_id}")
    return {**order, "source": source}


async def query_order(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    return await _query_order(args, ctx, source="order-primary")


async def query_order_replica(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    return await _query_order(args, ctx, source="order-replica")


async def issue_refund(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    await ctx.simulate_latency()
    order_id = str(args["order_id"]).strip().upper()
    async with backend.lock:
        order = backend.orders.get(order_id)
        if order is None:
            raise PermanentToolError(f"订单不存在: {order_id}")
        existing = backend.refunds.get(order_id)
        if existing is not None:
            return {**existing, "replayed": True}
        if order["status"] not in ("paid", "shipped"):
            raise PermanentToolError(
                f"订单 {order_id} 状态为 {order['status']}，不允许退款"
            )
        amount = round(float(args.get("amount", order["amount"])), 2)
        if amount <= 0 or amount > float(order["amount"]):
            raise PermanentToolError(
                f"退款金额 {amount} 超出有效范围（订单金额 {order['amount']}）"
            )
        refund = {
            "refund_id": _new_id("RF"),
            "order_id": order_id,
            "customer_id": order["customer_id"],
            "amount": amount,
            "currency": order["currency"],
            "reason": str(args.get("reason", "客户申请退款")),
            "status": "processed",
            "processed_at": _now(),
        }
        backend.refunds[order_id] = refund
        return dict(refund)


async def send_email(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    await ctx.simulate_latency()
    to = str(args["to"]).strip()
    subject = str(args["subject"]).strip()
    body = str(args["body"]).strip()
    if "@" not in to or any(char in to + subject for char in "\r\n"):
        raise PermanentToolError("收件邮箱或邮件主题不合法")
    message = {
        "message_id": _new_id("MAIL"),
        "to": to,
        "subject": subject,
        "body": body,
        "status": "sent",
        "sent_at": _now(),
    }
    async with backend.lock:
        backend.emails.append(message)
    return dict(message)


async def create_ticket(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    await ctx.simulate_latency()
    priority = str(args.get("priority", "medium"))
    if priority not in ("low", "medium", "high"):
        raise PermanentToolError(f"工单优先级不合法: {priority}")
    ticket = {
        "ticket_id": _new_id("TK"),
        "title": str(args["title"]).strip(),
        "description": str(args.get("description", "")),
        "priority": priority,
        "status": "open",
        "created_at": _now(),
    }
    async with backend.lock:
        backend.tickets[ticket["ticket_id"]] = ticket
    return dict(ticket)


async def check_stock(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    await ctx.simulate_latency()
    sku = str(args["sku"]).strip().upper()
    async with backend.lock:
        available = backend.stock.get(sku)
    if available is None:
        raise PermanentToolError(f"SKU 不存在: {sku}")
    return {"sku": sku, "available": available, "in_stock": available > 0}


def build_registry(
    settings: Settings, demo_backend: DemoBackend | None = None
) -> ToolRegistry:
    if demo_backend is not None:
        global backend
        backend = demo_backend

    registry = ToolRegistry()
    common = {
        "timeout_seconds": settings.tool_timeout_seconds,
        "max_attempts": settings.retry_max_attempts,
    }

    registry.register(
        ToolSpec(
            name="crm.lookup_customer",
            description="按客户号查询客户档案（主 CRM 接口）",
            scopes=("crm:read",),
            risk=RiskLevel.LOW,
            args_schema={
                "type": "object",
                "properties": {"customer_id": {"type": "string"}},
                "required": ["customer_id"],
            },
            handler=lookup_customer,
            fallbacks=("crm.lookup_customer_replica",),
            **common,
        )
    )
    registry.register(
        ToolSpec(
            name="crm.lookup_customer_replica",
            description="从只读副本查询客户档案（降级通道）",
            scopes=("crm:read",),
            risk=RiskLevel.LOW,
            args_schema={
                "type": "object",
                "properties": {"customer_id": {"type": "string"}},
                "required": ["customer_id"],
            },
            handler=lookup_customer_replica,
            internal=True,
            **common,
        )
    )
    registry.register(
        ToolSpec(
            name="order.query_order",
            description="按订单号查询订单状态与金额（主交易系统）",
            scopes=("order:read",),
            risk=RiskLevel.LOW,
            args_schema={
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
            },
            handler=query_order,
            fallbacks=("order.query_order_replica",),
            **common,
        )
    )
    registry.register(
        ToolSpec(
            name="order.query_order_replica",
            description="从只读副本查询订单（降级通道）",
            scopes=("order:read",),
            risk=RiskLevel.LOW,
            args_schema={
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
            },
            handler=query_order_replica,
            internal=True,
            **common,
        )
    )
    registry.register(
        ToolSpec(
            name="billing.issue_refund",
            description="发起订单退款（高风险写操作，需要人工审批）",
            scopes=("billing:refund",),
            risk=RiskLevel.HIGH,
            args_schema={
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "amount": {"type": "number"},
                    "reason": {"type": "string"},
                },
                "required": ["order_id"],
            },
            handler=issue_refund,
            requires_approval=True,
            **common,
        )
    )
    registry.register(
        ToolSpec(
            name="notification.send_email",
            description="向客户发送业务通知邮件",
            scopes=("notify:send",),
            risk=RiskLevel.MEDIUM,
            args_schema={
                "type": "object",
                "properties": {
                    "to": {"type": "string"},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                },
                "required": ["to", "subject", "body"],
            },
            handler=send_email,
            **common,
        )
    )
    registry.register(
        ToolSpec(
            name="ticket.create_ticket",
            description="创建客服工单",
            scopes=("ticket:write",),
            risk=RiskLevel.LOW,
            args_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "priority": {"type": "string"},
                },
                "required": ["title"],
            },
            handler=create_ticket,
            **common,
        )
    )
    registry.register(
        ToolSpec(
            name="inventory.check_stock",
            description="查询 SKU 可用库存",
            scopes=("inventory:read",),
            risk=RiskLevel.LOW,
            args_schema={
                "type": "object",
                "properties": {"sku": {"type": "string"}},
                "required": ["sku"],
            },
            handler=check_stock,
            **common,
        )
    )
    return registry
