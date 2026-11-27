from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

EmitFn = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass(frozen=True)
class RouteDecision:
    purpose: str
    model: str
    provider: str
    complexity: str
    reason: str


@dataclass
class ModelResponse:
    content: str
    model: str
    provider: str
    latency_ms: int
    fallback: bool = False
    error: str | None = None


class LLMProvider(Protocol):
    name: str

    async def complete(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> str: ...
