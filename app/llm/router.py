from __future__ import annotations

import time

from app.config import Settings
from app.domain.enums import AuditEvent
from app.llm.base import EmitFn, ModelResponse, RouteDecision
from app.llm.providers import (
    AnthropicCompatibleProvider,
    MockProvider,
    OpenAICompatibleProvider,
)


class ModelRouter:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.mock_provider = MockProvider()
        self._providers = {
            "mock": self.mock_provider,
            "openai": OpenAICompatibleProvider(
                base_url=settings.openai_base_url,
                api_key=settings.openai_api_key,
                timeout=settings.llm_timeout_seconds,
            ),
            "anthropic": AnthropicCompatibleProvider(
                base_url=settings.anthropic_base_url,
                api_key=settings.anthropic_api_key,
                timeout=settings.llm_timeout_seconds,
            ),
        }

    def decide(self, purpose: str, complexity: str) -> RouteDecision:
        if self.settings.llm_mode == "anthropic":
            reason = {
                "plan": "规划任务使用 Anthropic 兼容模型",
                "review": "步骤审核使用 Anthropic 兼容模型",
                "summary": "执行摘要使用 Anthropic 兼容模型",
            }.get(purpose, "Anthropic 兼容模型")
            return RouteDecision(
                purpose=purpose,
                model=self.settings.anthropic_model,
                provider="anthropic",
                complexity=complexity,
                reason=reason,
            )
        provider = "openai" if self.settings.llm_mode == "openai" else "mock"
        if purpose == "plan":
            if complexity == "low":
                return RouteDecision(
                    purpose=purpose,
                    model=self.settings.reviewer_model,
                    provider=provider,
                    complexity=complexity,
                    reason="低复杂度任务路由到经济模型",
                )
            return RouteDecision(
                purpose=purpose,
                model=self.settings.planner_model,
                provider=provider,
                complexity=complexity,
                reason="规划任务需要强模型",
            )
        if purpose == "review":
            return RouteDecision(
                purpose=purpose,
                model=self.settings.reviewer_model,
                provider=provider,
                complexity=complexity,
                reason="步骤审核使用经济模型",
            )
        return RouteDecision(
            purpose=purpose,
            model=self.settings.summarizer_model,
            provider=provider,
            complexity=complexity,
            reason="摘要生成使用经济模型",
        )

    async def complete(
        self,
        purpose: str,
        messages: list[dict[str, str]],
        *,
        complexity: str = "normal",
        emit: EmitFn | None = None,
    ) -> ModelResponse:
        route = self.decide(purpose, complexity)
        if emit is not None:
            await emit(
                AuditEvent.MODEL_ROUTED.value,
                {
                    "purpose": route.purpose,
                    "model": route.model,
                    "provider": route.provider,
                    "complexity": route.complexity,
                    "reason": route.reason,
                },
            )

        started = time.perf_counter()
        try:
            content = await self._providers[route.provider].complete(
                route.model,
                messages,
                timeout=self.settings.llm_timeout_seconds,
            )
            latency = int((time.perf_counter() - started) * 1000)
            return ModelResponse(
                content=content,
                model=route.model,
                provider=route.provider,
                latency_ms=latency,
            )
        except Exception as exc:  # noqa: BLE001 - provider failure must not stop the workflow
            error = str(exc)
            if emit is not None:
                await emit(
                    AuditEvent.MODEL_FALLBACK.value,
                    {
                        "purpose": route.purpose,
                        "failed_model": route.model,
                        "failed_provider": route.provider,
                        "fallback_model": self.settings.fallback_model,
                        "reason": error,
                    },
                )
            content = await self.mock_provider.complete(
                self.settings.fallback_model,
                messages,
                timeout=self.settings.llm_timeout_seconds,
            )
            latency = int((time.perf_counter() - started) * 1000)
            return ModelResponse(
                content=content,
                model=self.settings.fallback_model,
                provider="mock",
                latency_ms=latency,
                fallback=True,
                error=error,
            )
