from __future__ import annotations

import httpx
from fastapi import FastAPI

from tests.conftest import (
    APPROVER,
    VIEWER,
    audit_types,
    create_run,
    decide,
    get_audit,
    pending_approval,
    wait_for_status,
)

REFUND_GOAL = "查询客户 C001 的订单 O1001 并退款，然后通知客户"


async def test_refund_requires_approval_and_completes(
    client: httpx.AsyncClient, running_app: FastAPI
) -> None:
    run = await create_run(client, REFUND_GOAL)
    paused = await wait_for_status(
        client, run["id"], {"awaiting_approval", "failed", "rejected"}
    )
    assert paused["status"] == "awaiting_approval"
    statuses = {step["id"]: step["status"] for step in paused["plan"]["steps"]}
    assert statuses == {
        "customer": "succeeded",
        "order": "succeeded",
        "refund": "pending",
        "notify": "pending",
    }

    approval = await pending_approval(client, run["id"])
    assert approval["kind"] == "tool"
    assert approval["tool"] == "billing.issue_refund"
    assert approval["args"]["order_id"] == "O1001"

    response = await decide(
        client, run["id"], approval["id"], approved=True, note="金额与订单一致"
    )
    assert response.status_code == 200, response.text

    final = await wait_for_status(
        client, run["id"], {"completed", "failed", "rejected"}
    )
    assert final["status"] == "completed"
    assert final["error"] is None
    steps = {step["id"]: step for step in final["plan"]["steps"]}
    assert steps["refund"]["result"]["status"] == "processed"
    assert steps["refund"]["result"]["refund_id"].startswith("RF-")
    assert steps["notify"]["result"]["to"] == "zhang.wei@example.com"
    assert final["result"]["summary"].startswith("流程执行完成")
    assert final["completed_at"] is not None

    assert len(running_app.state.demo_backend.refunds) == 1
    assert len(running_app.state.demo_backend.emails) == 1

    audit = await get_audit(client, run["id"])
    assert audit["chain_valid"] is True
    types = audit_types(audit)
    for expected in (
        "run.created",
        "plan.created",
        "plan.approved",
        "approval.requested",
        "approval.granted",
        "tool.succeeded",
        "step.succeeded",
        "review.passed",
        "run.completed",
    ):
        assert expected in types
    assert "model.routed" in types


async def test_two_stage_approval_plan_then_tool(
    client: httpx.AsyncClient,
) -> None:
    run = await create_run(client, REFUND_GOAL, require_plan_approval=True)
    await wait_for_status(client, run["id"], {"awaiting_plan_approval"})
    plan_approval = await pending_approval(client, run["id"])
    assert plan_approval["kind"] == "plan"
    response = await decide(client, run["id"], plan_approval["id"], approved=True)
    assert response.status_code == 200, response.text

    await wait_for_status(client, run["id"], {"awaiting_approval"})
    tool_approval = await pending_approval(client, run["id"])
    assert tool_approval["kind"] == "tool"
    response = await decide(client, run["id"], tool_approval["id"], approved=True)
    assert response.status_code == 200, response.text

    final = await wait_for_status(
        client, run["id"], {"completed", "failed", "rejected"}
    )
    assert final["status"] == "completed"
    types = audit_types(await get_audit(client, run["id"]))
    assert types.count("approval.granted") == 2
    assert "plan.approved" in types
    assert "run.completed" in types


async def test_rejected_approval_stops_high_risk_tool(
    client: httpx.AsyncClient, running_app: FastAPI
) -> None:
    run = await create_run(client, REFUND_GOAL)
    await wait_for_status(client, run["id"], {"awaiting_approval"})
    approval = await pending_approval(client, run["id"])

    response = await decide(
        client, run["id"], approval["id"], approved=False, note="退款理由不充分"
    )
    assert response.status_code == 200, response.text

    final = await wait_for_status(
        client, run["id"], {"completed", "failed", "rejected"}
    )
    assert final["status"] == "rejected"
    steps = {step["id"]: step for step in final["plan"]["steps"]}
    assert steps["refund"]["status"] == "rejected"
    assert steps["notify"]["status"] == "pending"
    assert running_app.state.demo_backend.refunds == {}
    assert running_app.state.demo_backend.emails == []

    audit = await get_audit(client, run["id"])
    assert audit["chain_valid"] is True
    types = audit_types(audit)
    assert "approval.rejected" in types
    assert "run.rejected" in types
    refund_successes = [
        event
        for event in audit["events"]
        if event["event_type"] == "tool.succeeded"
        and event["payload"].get("tool") == "billing.issue_refund"
    ]
    assert refund_successes == []


async def test_plan_approval_gate_approve(
    client: httpx.AsyncClient,
) -> None:
    run = await create_run(client, "查询客户 C002", require_plan_approval=True)
    paused = await wait_for_status(
        client, run["id"], {"awaiting_plan_approval", "failed"}
    )
    assert paused["status"] == "awaiting_plan_approval"
    approval = await pending_approval(client, run["id"])
    assert approval["kind"] == "plan"

    response = await decide(client, run["id"], approval["id"], approved=True)
    assert response.status_code == 200, response.text
    final = await wait_for_status(
        client, run["id"], {"completed", "failed", "rejected"}
    )
    assert final["status"] == "completed"
    assert final["plan"]["steps"][0]["result"]["id"] == "C002"

    audit = await get_audit(client, run["id"])
    assert "plan.approval_requested" in audit_types(audit)
    assert "plan.approved" in audit_types(audit)


async def test_plan_approval_gate_reject(
    client: httpx.AsyncClient, running_app: FastAPI
) -> None:
    run = await create_run(client, "查询订单 O1001", require_plan_approval=True)
    await wait_for_status(client, run["id"], {"awaiting_plan_approval"})
    approval = await pending_approval(client, run["id"])
    assert approval["kind"] == "plan"

    response = await decide(
        client, run["id"], approval["id"], approved=False, note="无需执行"
    )
    assert response.status_code == 200, response.text
    final = await wait_for_status(
        client, run["id"], {"completed", "failed", "rejected"}
    )
    assert final["status"] == "rejected"
    audit = await get_audit(client, run["id"])
    types = audit_types(audit)
    assert "plan.rejected" in types
    assert "tool.started" not in types
    assert running_app.state.demo_backend.refunds == {}


async def test_viewer_permission_denied(
    client: httpx.AsyncClient, running_app: FastAPI
) -> None:
    run = await create_run(client, REFUND_GOAL, headers=VIEWER)
    final = await wait_for_status(
        client, run["id"], {"completed", "failed", "rejected"}
    )
    assert final["status"] == "failed"
    assert "权限" in (final["error"] or "")
    steps = {step["id"]: step for step in final["plan"]["steps"]}
    assert steps["refund"]["status"] == "failed"
    assert running_app.state.demo_backend.refunds == {}

    approvals = await client.get(
        "/api/v1/approvals",
        params={"status": "pending"},
    )
    assert all(item["run_id"] != run["id"] for item in approvals.json())
    audit = await get_audit(client, run["id"])
    assert "permission.denied" in audit_types(audit)
    assert "approval.requested" not in audit_types(audit)


async def test_unrecognized_goal_fails_with_guidance(
    client: httpx.AsyncClient,
) -> None:
    run = await create_run(client, "请帮我处理一下这个事情")
    final = await wait_for_status(
        client, run["id"], {"completed", "failed", "rejected"}
    )
    assert final["status"] == "failed"
    assert "未能识别可执行任务" in (final["error"] or "")
    audit = await get_audit(client, run["id"])
    assert "plan.failed" in audit_types(audit)


async def test_approval_requires_approver_role(
    client: httpx.AsyncClient,
) -> None:
    run = await create_run(client, REFUND_GOAL)
    await wait_for_status(client, run["id"], {"awaiting_approval"})
    approval = await pending_approval(client, run["id"])

    forbidden = await decide(
        client,
        run["id"],
        approval["id"],
        approved=True,
        headers={"X-User-Id": "alice", "X-Role": "operator"},
    )
    assert forbidden.status_code == 403

    approved = await decide(
        client, run["id"], approval["id"], approved=True, headers=APPROVER
    )
    assert approved.status_code == 200

    duplicate = await decide(
        client, run["id"], approval["id"], approved=True, headers=APPROVER
    )
    assert duplicate.status_code == 409

    await wait_for_status(client, run["id"], {"completed", "failed", "rejected"})
