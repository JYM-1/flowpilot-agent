from __future__ import annotations

from dataclasses import dataclass

ROLE_SCOPES: dict[str, frozenset[str]] = {
    "operator": frozenset(
        {
            "crm:read",
            "order:read",
            "inventory:read",
            "notify:send",
            "ticket:write",
            "billing:refund",
        }
    ),
    "approver": frozenset(
        {
            "crm:read",
            "order:read",
            "inventory:read",
            "notify:send",
            "ticket:write",
            "billing:refund",
            "approval:decide",
        }
    ),
    "admin": frozenset({"*"}),
    "viewer": frozenset({"crm:read", "order:read", "inventory:read"}),
}

ROLES = tuple(ROLE_SCOPES.keys())
APPROVER_ROLES = frozenset({"approver", "admin"})


@dataclass(frozen=True)
class Actor:
    user_id: str
    role: str


def scopes_for(role: str) -> frozenset[str]:
    return ROLE_SCOPES.get(role, frozenset())


def has_scopes(role: str, required: tuple[str, ...] | list[str]) -> bool:
    scopes = scopes_for(role)
    return "*" in scopes or set(required).issubset(scopes)


def can_decide(role: str) -> bool:
    return role in APPROVER_ROLES
