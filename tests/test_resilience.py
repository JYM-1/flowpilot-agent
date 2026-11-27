from __future__ import annotations

import httpx
from fastapi import FastAPI

from tests.conftest import (
    create_run,
    decide,
    get_audit,
    pending_approval,
    wait_for_status,
)


async def test_retry_after_transient_timeout(
    client: httpx.AsyncClient,
) -> None:
    run = await create_run(
        client,
        "查询订单 O1001",
        faults={"order.query_order": "timeout_once"},
    )
    final = await wait_for_status(
        client, run["id"], {"completed", "failed", "rejected"}
    )
    assert final["status"] == "completed"
    step = final["plan"]["steps"][0]
    assert step["status"] == "succeeded"
    assert step["attempts"] == 2
    assert step["result"]["source"] == "order-primary"

    audit = await get_audit(client, run["id"])
    types = [event["event_type"] for event in audit["events"]]
    assert "tool.timeout" in types
    assert "tool.retry" in types
    assert "tool.fallback" not in types
    assert audit["chain_valid"] is True


async def test_fallback_tool_on_persistent_failure(
    client: httpx.AsyncClient,
) -> None:
    run = await create_run(
        client,
        "查询订单 O1001",
        faults={"order.query_order": "error_always"},
    )
    final = await wait_for_status(
        client, run["id"], {"completed", "failed", "rejected"}
    )
    assert final["status"] == "completed"
    step = final["plan"]["steps"][0]
    assert step["status"] == "succeeded"
    assert step["attempts"] == 3
    assert step["result"]["source"] == "order-replica"

    audit = await get_audit(client, run["id"])
    types = [event["event_type"] for event in audit["events"]]
    assert "tool.retry" in types
    assert "tool.fallback" in types
    fallback_events = [
        event for event in audit["events"] if event["event_type"] == "tool.fallback"
    ]
    assert fallback_events[0]["payload"]["fallback"] == "order.query_order_replica"


async def test_refund_failure_marks_run_failed(
    client: httpx.AsyncClient, running_app: FastAPI
) -> None:
    run = await create_run(
        client,
        "查询客户 C001 的订单 O1001 并退款，然后通知客户",
        faults={"billing.issue_refund": "error_always"},
    )
    await wait_for_status(client, run["id"], {"awaiting_approval"})
    approval = await pending_approval(client, run["id"])
    response = await decide(client, run["id"], approval["id"], approved=True)
    assert response.status_code == 200

    final = await wait_for_status(
        client, run["id"], {"completed", "failed", "rejected"}
    )
    assert final["status"] == "failed"
    steps = {step["id"]: step for step in final["plan"]["steps"]}
    assert steps["refund"]["status"] == "failed"
    assert steps["refund"]["attempts"] == 3
    assert steps["notify"]["status"] == "pending"
    assert running_app.state.demo_backend.refunds == {}

    audit = await get_audit(client, run["id"])
    types = [event["event_type"] for event in audit["events"]]
    assert "tool.failed" in types
    assert "run.failed" in types
    assert audit["chain_valid"] is True


async def test_idempotent_execution_replays_cached_result(
    client: httpx.AsyncClient, running_app: FastAPI
) -> None:
    run = await create_run(client, "查询客户 C001")
    await wait_for_status(client, run["id"], {"completed", "failed", "rejected"})
    calls = 0

    from app.domain.enums import RiskLevel
    from app.tools.base import ToolContext, ToolSpec

    async def handler(args, ctx):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        return {"ok": True, "call": calls}

    spec = ToolSpec(
        name="test.idempotent_probe",
        description="idempotency probe",
        scopes=("crm:read",),
        risk=RiskLevel.LOW,
        args_schema={"type": "object", "properties": {}, "required": []},
        handler=handler,
        max_attempts=2,
    )
    running_app.state.registry.register(spec)
    ctx = ToolContext(
        run_id=run["id"],
        step_id="idem",
        actor_id="alice",
        role="operator",
        latency_ms=0,
    )

    first = await running_app.state.dispatcher.execute(spec=spec, args={}, ctx=ctx)
    second = await running_app.state.dispatcher.execute(spec=spec, args={}, ctx=ctx)

    assert calls == 1
    assert first.replayed is False
    assert second.replayed is True
    assert first.result == second.result == {"ok": True, "call": 1}
