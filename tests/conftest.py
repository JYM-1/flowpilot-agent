from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI

from app.config import Settings
from app.main import create_app

OPERATOR = {"X-User-Id": "alice", "X-Role": "operator"}
APPROVER = {"X-User-Id": "bob", "X-Role": "approver"}
VIEWER = {"X-User-Id": "eve", "X-Role": "viewer"}


@pytest.fixture
def app(tmp_path: Path) -> FastAPI:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'app.db'}",
        checkpoint_backend="memory",
        checkpoint_sqlite_path=str(tmp_path / "checkpoints.db"),
        tool_latency_ms=0,
        retry_base_delay_seconds=0,
        llm_mode="mock",
        log_level="WARNING",
    )
    return create_app(settings)


@pytest.fixture
async def running_app(app: FastAPI) -> AsyncIterator[FastAPI]:
    async with LifespanManager(app):
        yield app


@pytest.fixture
async def client(running_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=running_app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as http_client:
        yield http_client


async def create_run(
    client: httpx.AsyncClient,
    goal: str,
    *,
    role: str = "operator",
    headers: dict[str, str] | None = None,
    faults: dict[str, str] | None = None,
    require_plan_approval: bool = False,
) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/runs",
        json={
            "goal": goal,
            "faults": faults or {},
            "require_plan_approval": require_plan_approval,
        },
        headers=headers or {"X-User-Id": "alice", "X-Role": role},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def get_run(client: httpx.AsyncClient, run_id: str) -> dict[str, Any]:
    response = await client.get(f"/api/v1/runs/{run_id}")
    assert response.status_code == 200, response.text
    return response.json()


async def wait_for_status(
    client: httpx.AsyncClient,
    run_id: str,
    statuses: set[str],
    *,
    timeout: float = 10.0,
) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    latest: dict[str, Any] = {}
    while asyncio.get_running_loop().time() < deadline:
        latest = await get_run(client, run_id)
        if latest["status"] in statuses:
            return latest
        await asyncio.sleep(0.02)
    raise AssertionError(f"运行未进入状态 {statuses}，当前状态: {latest}")


async def pending_approval(client: httpx.AsyncClient, run_id: str) -> dict[str, Any]:
    response = await client.get("/api/v1/approvals", params={"status": "pending"})
    assert response.status_code == 200, response.text
    approvals = [item for item in response.json() if item["run_id"] == run_id]
    assert approvals, f"运行 {run_id} 没有待审批请求"
    return approvals[0]


async def decide(
    client: httpx.AsyncClient,
    run_id: str,
    approval_id: str,
    *,
    approved: bool,
    headers: dict[str, str] | None = None,
    note: str | None = None,
) -> httpx.Response:
    return await client.post(
        f"/api/v1/runs/{run_id}/approvals/{approval_id}/decision",
        json={"approved": approved, "note": note},
        headers=headers or APPROVER,
    )


async def get_audit(client: httpx.AsyncClient, run_id: str) -> dict[str, Any]:
    response = await client.get(f"/api/v1/runs/{run_id}/audit")
    assert response.status_code == 200, response.text
    return response.json()


def audit_types(audit: dict[str, Any]) -> list[str]:
    return [event["event_type"] for event in audit["events"]]
