from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from app.auth.permissions import has_scopes
from app.config import Settings
from app.db.repositories import ToolExecutionRepository
from app.domain.enums import AuditEvent, FaultPattern
from app.tools.base import (
    PermanentToolError,
    ToolContext,
    ToolError,
    ToolExecutionFailed,
    ToolPermissionError,
    ToolRegistry,
    ToolSpec,
    ToolTimeoutError,
    TransientToolError,
    validate_args,
)


@dataclass
class ToolOutcome:
    result: dict[str, Any]
    attempts: int
    fallback_used: str | None = None
    replayed: bool = False


class ToolDispatcher:
    def __init__(
        self,
        registry: ToolRegistry,
        executions: ToolExecutionRepository,
        settings: Settings,
    ) -> None:
        self.registry = registry
        self.executions = executions
        self.settings = settings

    async def authorize(self, spec: ToolSpec, ctx: ToolContext) -> None:
        if not has_scopes(ctx.role, spec.scopes):
            await ctx.emit(
                AuditEvent.PERMISSION_DENIED,
                {
                    "tool": spec.name,
                    "role": ctx.role,
                    "actor": ctx.actor_id,
                    "required_scopes": list(spec.scopes),
                },
            )
            raise ToolPermissionError(
                f"角色 {ctx.role} 缺少调用 {spec.name} 的权限: {', '.join(spec.scopes)}"
            )

    def _inject_fault(
        self, tool_name: str, attempt: int, faults: dict[str, str]
    ) -> None:
        pattern = faults.get(tool_name)
        if pattern is None:
            return
        active = pattern.endswith("_always") or attempt == 1
        if not active:
            return
        if pattern in (
            FaultPattern.TIMEOUT_ONCE.value,
            FaultPattern.TIMEOUT_ALWAYS.value,
        ):
            raise ToolTimeoutError(f"注入故障：工具 {tool_name} 模拟超时")
        raise TransientToolError(f"注入故障：工具 {tool_name} 模拟外部系统错误")

    async def execute(
        self,
        *,
        spec: ToolSpec,
        args: dict[str, Any],
        ctx: ToolContext,
        authorize: bool = True,
    ) -> ToolOutcome:
        validate_args(spec, args)
        if authorize:
            await self.authorize(spec, ctx)

        args_hash = hashlib.sha256(
            json.dumps(args, sort_keys=True, ensure_ascii=False, default=str).encode(
                "utf-8"
            )
        ).hexdigest()
        key = f"{ctx.run_id}:{ctx.step_id}:{spec.name}"

        existing = await self.executions.get_by_key(key)
        if (
            existing is not None
            and existing.status == "succeeded"
            and existing.result is not None
        ):
            await ctx.emit(
                AuditEvent.TOOL_IDEMPOTENT_REPLAY,
                {"tool": spec.name, "attempts": existing.attempts},
            )
            return ToolOutcome(
                result=existing.result,
                attempts=existing.attempts,
                replayed=True,
            )

        await self.executions.begin(
            key=key,
            run_id=ctx.run_id,
            step_id=ctx.step_id,
            tool=spec.name,
            args_hash=args_hash,
        )
        await ctx.emit(
            AuditEvent.TOOL_STARTED,
            {
                "tool": spec.name,
                "args_hash": args_hash,
                "max_attempts": spec.max_attempts,
                "timeout_seconds": spec.timeout_seconds,
                "fallbacks": list(spec.fallbacks),
            },
        )

        attempts = 0
        last_error: ToolError | None = None
        permanent = False

        while attempts < spec.max_attempts:
            attempts += 1
            timed_out = False
            try:
                self._inject_fault(spec.name, attempts, ctx.faults)
                await ctx.simulate_latency()
                result = await asyncio.wait_for(
                    spec.handler(args, ctx),
                    timeout=spec.timeout_seconds,
                )
                if not isinstance(result, dict):
                    raise PermanentToolError(f"工具 {spec.name} 返回值不是对象")
                await self.executions.mark_success(
                    key, result=result, attempts=attempts
                )
                await ctx.emit(
                    AuditEvent.TOOL_SUCCEEDED,
                    {"tool": spec.name, "attempts": attempts},
                )
                return ToolOutcome(result=result, attempts=attempts)
            except PermanentToolError as exc:
                last_error = exc
                permanent = True
            except ToolTimeoutError as exc:
                last_error = exc
                timed_out = True
            except ToolError as exc:
                last_error = exc
            except TimeoutError:
                last_error = ToolTimeoutError(
                    f"工具 {spec.name} 调用超时（{spec.timeout_seconds}s）"
                )
                timed_out = True
            except Exception as exc:  # noqa: BLE001 - external systems can fail unpredictably
                last_error = TransientToolError(f"工具 {spec.name} 执行异常: {exc}")

            if permanent:
                break
            if timed_out:
                await ctx.emit(
                    AuditEvent.TOOL_TIMEOUT,
                    {"tool": spec.name, "attempt": attempts, "error": str(last_error)},
                )
            if attempts < spec.max_attempts and last_error is not None:
                delay = self.settings.retry_base_delay_seconds * (2 ** (attempts - 1))
                await ctx.emit(
                    AuditEvent.TOOL_RETRY,
                    {
                        "tool": spec.name,
                        "attempt": attempts,
                        "delay_seconds": round(delay, 3),
                        "error": str(last_error),
                    },
                )
                if delay > 0:
                    await asyncio.sleep(delay)

        if last_error is not None and not permanent:
            for fallback_name in spec.fallbacks:
                try:
                    fallback_spec = self.registry.get(fallback_name)
                except ToolError:
                    continue
                if not has_scopes(ctx.role, fallback_spec.scopes):
                    continue
                await ctx.emit(
                    AuditEvent.TOOL_FALLBACK,
                    {
                        "tool": spec.name,
                        "fallback": fallback_spec.name,
                        "reason": str(last_error),
                    },
                )
                try:
                    await ctx.simulate_latency()
                    result = await asyncio.wait_for(
                        fallback_spec.handler(args, ctx),
                        timeout=fallback_spec.timeout_seconds,
                    )
                    if not isinstance(result, dict):
                        raise PermanentToolError(
                            f"备用工具 {fallback_spec.name} 返回值不是对象"
                        )
                    await self.executions.mark_success(
                        key, result=result, attempts=attempts
                    )
                    await ctx.emit(
                        AuditEvent.TOOL_SUCCEEDED,
                        {
                            "tool": spec.name,
                            "attempts": attempts,
                            "via_fallback": fallback_spec.name,
                        },
                    )
                    return ToolOutcome(
                        result=result,
                        attempts=attempts,
                        fallback_used=fallback_spec.name,
                    )
                except Exception as exc:  # noqa: BLE001
                    last_error = TransientToolError(
                        f"备用工具 {fallback_spec.name} 失败: {exc}"
                    )
                    continue

        error_message = str(last_error) if last_error else "工具执行失败"
        await self.executions.mark_failure(key, error=error_message, attempts=attempts)
        await ctx.emit(
            AuditEvent.TOOL_FAILED,
            {"tool": spec.name, "attempts": attempts, "error": error_message},
        )
        raise ToolExecutionFailed(error_message, attempts)
