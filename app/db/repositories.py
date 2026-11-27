from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from sqlalchemy import select, update

from app.db.database import Database
from app.db.models import Approval, AuditEventRow, Run, ToolExecution, utcnow

ZERO_HASH = "0" * 64


def _value(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _json_safe(value: Any) -> Any:
    def default(item: Any) -> Any:
        if isinstance(item, datetime):
            return item.isoformat()
        if isinstance(item, Enum):
            return item.value
        return str(item)

    return json.loads(json.dumps(value, ensure_ascii=False, default=default))


def _datetime_material(value: datetime) -> str:
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value.isoformat(timespec="microseconds")


def _audit_material(
    *,
    run_id: str,
    seq: int,
    event_type: str,
    actor: str,
    step_id: str | None,
    payload: dict[str, Any],
    created_at: datetime,
) -> str:
    return json.dumps(
        {
            "run_id": run_id,
            "seq": seq,
            "event_type": event_type,
            "actor": actor,
            "step_id": step_id,
            "payload": payload,
            "created_at": _datetime_material(created_at),
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )


class RunRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def create(
        self,
        *,
        goal: str,
        requester: str,
        role: str,
        require_plan_approval: bool,
        faults: dict[str, str],
    ) -> Run:
        run = Run(
            id=_new_id("run"),
            goal=goal,
            requester=requester,
            role=role,
            status="planning",
            require_plan_approval=require_plan_approval,
            faults=faults,
        )
        async with self.database.session() as session:
            session.add(run)
            await session.commit()
            await session.refresh(run)
        return run

    async def get(self, run_id: str) -> Run | None:
        async with self.database.session() as session:
            return await session.get(Run, run_id)

    async def list_recent(self, limit: int = 50) -> list[Run]:
        async with self.database.session() as session:
            result = await session.scalars(
                select(Run).order_by(Run.created_at.desc()).limit(limit)
            )
            return list(result)

    async def list_by_statuses(self, statuses: list[str]) -> list[Run]:
        async with self.database.session() as session:
            result = await session.scalars(select(Run).where(Run.status.in_(statuses)))
            return list(result)

    async def update_snapshot(
        self,
        run_id: str,
        *,
        status: str,
        plan: dict[str, Any] | None,
        result: dict[str, Any] | None,
        error: str | None,
        completed_at: datetime | None = None,
    ) -> Run | None:
        async with self.database.session() as session:
            run = await session.get(Run, run_id)
            if run is None:
                return None
            run.status = status
            run.plan = plan
            run.result = result
            run.error = error
            run.completed_at = completed_at
            run.updated_at = utcnow()
            await session.commit()
            await session.refresh(run)
            return run

    async def set_status(self, run_id: str, status: str) -> None:
        async with self.database.session() as session:
            await session.execute(
                update(Run)
                .where(Run.id == run_id)
                .values(status=status, updated_at=utcnow())
            )
            await session.commit()


class ApprovalRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def get(self, approval_id: str) -> Approval | None:
        async with self.database.session() as session:
            return await session.get(Approval, approval_id)

    async def get_or_create(
        self,
        *,
        run_id: str,
        kind: str,
        step_id: str | None,
        tool: str | None,
        args: dict[str, Any],
        reason: str,
    ) -> tuple[Approval, bool]:
        async with self.database.session() as session:
            existing = await session.scalar(
                select(Approval).where(
                    Approval.run_id == run_id,
                    Approval.kind == kind,
                    Approval.step_id == step_id,
                )
            )
            if existing is not None:
                return existing, False

            approval = Approval(
                id=_new_id("ap"),
                run_id=run_id,
                kind=kind,
                step_id=step_id,
                tool=tool,
                args=_json_safe(args),
                reason=reason,
                status="pending",
            )
            session.add(approval)
            try:
                await session.commit()
            except Exception:
                await session.rollback()
                existing = await session.scalar(
                    select(Approval).where(
                        Approval.run_id == run_id,
                        Approval.kind == kind,
                        Approval.step_id == step_id,
                    )
                )
                if existing is None:
                    raise
                return existing, False
            await session.refresh(approval)
            return approval, True

    async def decide(
        self,
        approval_id: str,
        *,
        approved: bool,
        decided_by: str,
        note: str | None,
    ) -> tuple[Approval | None, bool]:
        status = "approved" if approved else "rejected"
        async with self.database.session() as session:
            result = await session.execute(
                update(Approval)
                .where(Approval.id == approval_id, Approval.status == "pending")
                .values(
                    status=status,
                    decided_at=utcnow(),
                    decided_by=decided_by,
                    decision_note=note,
                )
            )
            changed = result.rowcount == 1
            await session.commit()
            approval = await session.get(Approval, approval_id)
            return approval, changed

    async def pending_for_run(self, run_id: str) -> Approval | None:
        async with self.database.session() as session:
            return await session.scalar(
                select(Approval)
                .where(Approval.run_id == run_id, Approval.status == "pending")
                .order_by(Approval.requested_at.asc())
                .limit(1)
            )

    async def list(
        self, *, status: str | None = None, limit: int = 100
    ) -> list[Approval]:
        async with self.database.session() as session:
            query = select(Approval).order_by(Approval.requested_at.desc()).limit(limit)
            if status is not None:
                query = query.where(Approval.status == status)
            result = await session.scalars(query)
            return list(result)


class ToolExecutionRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def get_by_key(self, key: str) -> ToolExecution | None:
        async with self.database.session() as session:
            return await session.scalar(
                select(ToolExecution).where(ToolExecution.idempotency_key == key)
            )

    async def begin(
        self,
        *,
        key: str,
        run_id: str,
        step_id: str,
        tool: str,
        args_hash: str,
    ) -> None:
        async with self.database.session() as session:
            record = await session.scalar(
                select(ToolExecution).where(ToolExecution.idempotency_key == key)
            )
            if record is None:
                session.add(
                    ToolExecution(
                        id=_new_id("tx"),
                        idempotency_key=key,
                        run_id=run_id,
                        step_id=step_id,
                        tool=tool,
                        args_hash=args_hash,
                        status="running",
                    )
                )
            else:
                record.status = "running"
                record.args_hash = args_hash
                record.updated_at = utcnow()
            await session.commit()

    async def mark_success(
        self, key: str, *, result: dict[str, Any], attempts: int
    ) -> None:
        async with self.database.session() as session:
            record = await session.scalar(
                select(ToolExecution).where(ToolExecution.idempotency_key == key)
            )
            if record is None:
                return
            record.status = "succeeded"
            record.result = _json_safe(result)
            record.attempts = attempts
            record.error = None
            record.updated_at = utcnow()
            await session.commit()

    async def mark_failure(self, key: str, *, error: str, attempts: int) -> None:
        async with self.database.session() as session:
            record = await session.scalar(
                select(ToolExecution).where(ToolExecution.idempotency_key == key)
            )
            if record is None:
                return
            record.status = "failed"
            record.error = error
            record.attempts = attempts
            record.updated_at = utcnow()
            await session.commit()


class AuditRepository:
    def __init__(self, database: Database) -> None:
        self.database = database
        self._lock = asyncio.Lock()

    async def append(
        self,
        run_id: str,
        event_type: str | Enum,
        *,
        actor: str,
        payload: dict[str, Any] | None = None,
        step_id: str | None = None,
    ) -> AuditEventRow:
        event_type_value = str(_value(event_type))
        payload_value = _json_safe(payload or {})
        async with self._lock, self.database.session() as session:
            last = await session.scalar(
                select(AuditEventRow)
                .where(AuditEventRow.run_id == run_id)
                .order_by(AuditEventRow.seq.desc())
                .limit(1)
            )
            seq = last.seq + 1 if last else 1
            prev_hash = last.hash if last else ZERO_HASH
            created_at = utcnow()
            material = _audit_material(
                run_id=run_id,
                seq=seq,
                event_type=event_type_value,
                actor=actor,
                step_id=step_id,
                payload=payload_value,
                created_at=created_at,
            )
            digest = hashlib.sha256((prev_hash + material).encode("utf-8")).hexdigest()
            event = AuditEventRow(
                id=_new_id("ev"),
                run_id=run_id,
                seq=seq,
                event_type=event_type_value,
                actor=actor,
                step_id=step_id,
                payload=payload_value,
                prev_hash=prev_hash,
                hash=digest,
                created_at=created_at,
            )
            session.add(event)
            await session.commit()
            await session.refresh(event)
            return event

    async def list_for_run(self, run_id: str) -> list[AuditEventRow]:
        async with self.database.session() as session:
            result = await session.scalars(
                select(AuditEventRow)
                .where(AuditEventRow.run_id == run_id)
                .order_by(AuditEventRow.seq.asc())
            )
            return list(result)

    @staticmethod
    def verify_chain(events: list[AuditEventRow]) -> bool:
        expected_prev = ZERO_HASH
        for event in events:
            if event.prev_hash != expected_prev:
                return False
            material = _audit_material(
                run_id=event.run_id,
                seq=event.seq,
                event_type=event.event_type,
                actor=event.actor,
                step_id=event.step_id,
                payload=event.payload or {},
                created_at=event.created_at,
            )
            expected_hash = hashlib.sha256(
                (event.prev_hash + material).encode("utf-8")
            ).hexdigest()
            if event.hash != expected_hash:
                return False
            expected_prev = event.hash
        return True
