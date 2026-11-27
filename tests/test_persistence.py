from __future__ import annotations

from pathlib import Path

import httpx
from asgi_lifespan import LifespanManager

from app.config import Settings
from app.main import create_app
from tests.conftest import (
    APPROVER,
    create_run,
    decide,
    get_audit,
    pending_approval,
    wait_for_status,
)

REFUND_GOAL = "查询客户 C001 的订单 O1001 并退款，然后通知客户"


def _settings(path: Path) -> Settings:
    return Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{path / 'persist.db'}",
        checkpoint_backend="sqlite",
        checkpoint_sqlite_path=str(path / "checkpoints.db"),
        tool_latency_ms=0,
        retry_base_delay_seconds=0,
        llm_mode="mock",
        log_level="WARNING",
    )


async def test_pending_approval_survives_restart(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    first_app = create_app(settings)
    async with LifespanManager(first_app):
        transport = httpx.ASGITransport(app=first_app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            run = await create_run(client, REFUND_GOAL)
            paused = await wait_for_status(client, run["id"], {"awaiting_approval"})
            assert paused["status"] == "awaiting_approval"
            approval = await pending_approval(client, run["id"])
            assert approval["tool"] == "billing.issue_refund"

    second_app = create_app(settings)
    async with LifespanManager(second_app):
        transport = httpx.ASGITransport(app=second_app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            restored = await wait_for_status(
                client, run["id"], {"awaiting_approval", "failed"}
            )
            assert restored["status"] == "awaiting_approval"
            restored_approval = await pending_approval(client, run["id"])
            assert restored_approval["id"] == approval["id"]

            response = await decide(
                client,
                run["id"],
                restored_approval["id"],
                approved=True,
                headers=APPROVER,
            )
            assert response.status_code == 200, response.text

            final = await wait_for_status(
                client, run["id"], {"completed", "failed", "rejected"}
            )
            assert final["status"] == "completed"
            assert len(second_app.state.demo_backend.refunds) == 1

            audit = await get_audit(client, run["id"])
            assert audit["chain_valid"] is True
            recovered = [
                event
                for event in audit["events"]
                if event["event_type"] == "run.recovered"
            ]
            assert recovered
            assert recovered[-1]["payload"]["action"] == "await_approval"
