from __future__ import annotations

from app.config import Settings
from app.llm.router import ModelRouter


def test_router_selects_model_by_purpose_and_complexity() -> None:
    settings = Settings(
        _env_file=None,
        llm_mode="mock",
        planner_model="strong-model",
        reviewer_model="cheap-model",
        summarizer_model="summary-model",
    )
    router = ModelRouter(settings)

    assert router.decide("plan", "high").model == "strong-model"
    assert router.decide("plan", "normal").model == "strong-model"
    assert router.decide("plan", "low").model == "cheap-model"
    assert router.decide("review", "normal").model == "cheap-model"
    assert router.decide("summary", "low").model == "summary-model"


def test_router_uses_anthropic_provider_and_model() -> None:
    settings = Settings(
        _env_file=None,
        llm_mode="anthropic",
        anthropic_api_key="test-key",
        anthropic_model="claude-sonnet-5",
    )
    router = ModelRouter(settings)

    route = router.decide("plan", "normal")
    assert route.provider == "anthropic"
    assert route.model == "claude-sonnet-5"
    assert router.decide("review", "normal").provider == "anthropic"
    assert router.decide("summary", "normal").model == "claude-sonnet-5"


async def test_router_falls_back_when_provider_fails() -> None:
    settings = Settings(
        _env_file=None,
        llm_mode="openai",
        openai_api_key=None,
        fallback_model="fallback-model",
    )
    router = ModelRouter(settings)
    events: list[tuple[str, dict]] = []

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    response = await router.complete(
        "plan",
        [
            {"role": "system", "content": "你是业务流程规划器"},
            {"role": "user", "content": "查询订单 O1001"},
        ],
        complexity="normal",
        emit=emit,
    )

    assert response.fallback is True
    assert response.model == "fallback-model"
    assert response.provider == "mock"
    assert response.content
    assert [event[0] for event in events] == ["model.routed", "model.fallback"]
    assert events[1][1]["fallback_model"] == "fallback-model"
