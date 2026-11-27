from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.domain.enums import AuditEvent, RiskLevel

EmitFn = Callable[[str, dict[str, Any], str | None], Awaitable[None]]
ToolHandler = Callable[[dict[str, Any], "ToolContext"], Awaitable[dict[str, Any]]]


class ToolError(Exception):
    """Base class for tool failures."""


class TransientToolError(ToolError):
    """A failure worth retrying, such as a network or dependency error."""


class PermanentToolError(ToolError):
    """A failure that retries cannot fix, such as invalid input or missing data."""


class ToolTimeoutError(TransientToolError):
    """The tool call exceeded its timeout budget."""


class ToolPermissionError(ToolError):
    """The current role is not allowed to use the tool."""


class ToolLookupError(ToolError):
    """The requested tool is not registered."""


class ToolExecutionFailed(Exception):
    def __init__(self, message: str, attempts: int = 0) -> None:
        super().__init__(message)
        self.attempts = attempts


@dataclass
class ToolContext:
    run_id: str
    step_id: str
    actor_id: str
    role: str
    faults: dict[str, str] = field(default_factory=dict)
    latency_ms: int = 0
    emit_fn: EmitFn | None = None

    async def emit(
        self,
        event_type: str | AuditEvent,
        payload: dict[str, Any] | None = None,
        *,
        step_id: str | None = None,
    ) -> None:
        if self.emit_fn is None:
            return
        value = (
            event_type.value if isinstance(event_type, AuditEvent) else str(event_type)
        )
        await self.emit_fn(
            value, payload or {}, step_id if step_id is not None else self.step_id
        )

    async def simulate_latency(self) -> None:
        if self.latency_ms > 0:
            await asyncio.sleep(self.latency_ms / 1000)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    scopes: tuple[str, ...]
    risk: RiskLevel
    args_schema: dict[str, Any]
    handler: ToolHandler
    timeout_seconds: float = 2.0
    max_attempts: int = 3
    fallbacks: tuple[str, ...] = ()
    requires_approval: bool = False
    internal: bool = False


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"工具重复注册: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise ToolLookupError(f"未注册的工具: {name}") from exc

    def has(self, name: str) -> bool:
        return name in self._tools

    def all(self, *, include_internal: bool = False) -> list[ToolSpec]:
        specs = self._tools.values()
        if not include_internal:
            specs = [spec for spec in specs if not spec.internal]
        return sorted(specs, key=lambda spec: spec.name)


def validate_args(spec: ToolSpec, args: dict[str, Any]) -> None:
    schema = spec.args_schema
    properties = schema.get("properties", {})
    for key in schema.get("required", []):
        if key not in args or args[key] is None:
            raise PermanentToolError(f"工具 {spec.name} 缺少参数: {key}")

    type_checks: dict[str, Callable[[Any], bool]] = {
        "string": lambda value: isinstance(value, str),
        "number": lambda value: (
            isinstance(value, (int, float)) and not isinstance(value, bool)
        ),
        "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
        "boolean": lambda value: isinstance(value, bool),
        "object": lambda value: isinstance(value, dict),
        "array": lambda value: isinstance(value, list),
    }
    for key, prop in properties.items():
        if key not in args or args[key] is None:
            continue
        expected = prop.get("type")
        checker = type_checks.get(expected)
        if checker is not None and not checker(args[key]):
            raise PermanentToolError(
                f"工具 {spec.name} 参数 {key} 类型错误，期望 {expected}"
            )
