from __future__ import annotations

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from app.db.models import AuditEventRow
from tests.conftest import create_run, get_audit, wait_for_status


async def test_audit_chain_detects_tampering(
    client: httpx.AsyncClient, running_app: FastAPI
) -> None:
    run = await create_run(client, "查询客户 C001")
    await wait_for_status(client, run["id"], {"completed", "failed", "rejected"})

    audit = await get_audit(client, run["id"])
    assert audit["chain_valid"] is True
    assert len(audit["events"]) >= 5

    async with running_app.state.db.session() as session:
        event = await session.scalar(
            select(AuditEventRow)
            .where(AuditEventRow.run_id == run["id"])
            .order_by(AuditEventRow.seq.asc())
            .limit(1)
        )
        assert event is not None
        event.payload = {"tampered": True}
        await session.commit()

    tampered = await get_audit(client, run["id"])
    assert tampered["chain_valid"] is False


async def test_tool_catalog_exposes_risk_and_hides_internal(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/api/v1/tools")
    assert response.status_code == 200, response.text
    tools = {item["name"]: item for item in response.json()}
    assert "crm.lookup_customer" in tools
    assert "billing.issue_refund" in tools
    assert "order.query_order_replica" not in tools
    assert tools["billing.issue_refund"]["risk"] == "high"
    assert tools["billing.issue_refund"]["requires_approval"] is True
    assert tools["order.query_order"]["fallbacks"] == ["order.query_order_replica"]

    internal = await client.get("/api/v1/tools", params={"include_internal": True})
    internal_tools = {item["name"] for item in internal.json()}
    assert "order.query_order_replica" in internal_tools


async def test_fault_injection_rejects_unknown_tool(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(
        "/api/v1/runs",
        json={
            "goal": "查询订单 O1001",
            "faults": {"no.such.tool": "error_once"},
        },
        headers={"X-User-Id": "alice", "X-Role": "operator"},
    )
    assert response.status_code == 400
    assert "未注册工具" in response.json()["detail"]


async def test_health_endpoint(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/healthz")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["checkpoint"] == "memory"
    assert data["redis"] == "disabled"
    assert data["llm"]["provider"] == "mock"
    assert data["llm"]["configured"] is True
