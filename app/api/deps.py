from __future__ import annotations

from fastapi import HTTPException, Request

from app.auth.permissions import ROLES, Actor


def actor_from_request(request: Request) -> Actor:
    user_id = (request.headers.get("X-User-Id") or "demo-user").strip()
    role = (request.headers.get("X-Role") or "operator").strip()
    if role not in ROLES:
        raise HTTPException(
            status_code=400,
            detail=f"未知角色 {role}，可选值：{', '.join(ROLES)}",
        )
    if len(user_id) > 128:
        raise HTTPException(status_code=400, detail="用户标识过长")
    return Actor(user_id=user_id, role=role)
