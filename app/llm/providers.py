from __future__ import annotations

import httpx
from anthropic import AsyncAnthropic


class MockProvider:
    """Deterministic offline model used by default for reproducible demos."""

    name = "mock"

    async def complete(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> str:
        system = next(
            (
                message["content"]
                for message in messages
                if message.get("role") == "system"
            ),
            "",
        )
        if "规划" in system:
            return "规则规划器：识别客户、订单、退款、通知等实体与动作，生成带校验断言的步骤。"
        if "审核" in system:
            return "规则审核器：依据步骤断言核对关键字段与状态。"
        if "摘要" in system:
            return "离线模型摘要：流程按计划执行，详情见步骤结果与审计记录。"
        return "离线模拟模型响应。"


class OpenAICompatibleProvider:
    name = "openai-compatible"

    def __init__(self, *, base_url: str, api_key: str | None, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    async def complete(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> str:
        if not self.api_key:
            raise RuntimeError("LLM_MODE=openai 但未配置 OPENAI_API_KEY")
        async with httpx.AsyncClient(timeout=timeout or self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": model,
                    "messages": messages,
                    "temperature": 0.1,
                },
            )
            response.raise_for_status()
            data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("模型返回空 choices")
        return str(choices[0]["message"].get("content") or "")


class AnthropicCompatibleProvider:
    """Anthropic Messages API, including Anthropic-compatible gateways."""

    name = "anthropic"

    def __init__(self, *, base_url: str, api_key: str | None, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    async def complete(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> str:
        if not self.api_key:
            raise RuntimeError("LLM_MODE=anthropic 但未配置 ANTHROPIC_API_KEY")
        system_parts = [
            message["content"]
            for message in messages
            if message.get("role") == "system"
        ]
        conversation = [
            {"role": message["role"], "content": message["content"]}
            for message in messages
            if message.get("role") in ("user", "assistant")
        ]
        if not conversation:
            raise RuntimeError("Anthropic 请求缺少 user 消息")
        request: dict = {
            "model": model,
            "max_tokens": 2048,
            "messages": conversation,
        }
        if system_parts:
            request["system"] = "\n".join(system_parts)
        client = AsyncAnthropic(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=timeout or self.timeout,
            max_retries=0,
        )
        try:
            response = await client.messages.create(**request)
        finally:
            await client.close()
        text = "".join(block.text for block in response.content if block.type == "text")
        if not text.strip():
            raise RuntimeError("Anthropic 返回空文本")
        return text
