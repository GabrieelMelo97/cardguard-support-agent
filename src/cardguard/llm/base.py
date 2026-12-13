"""Normalized LLM messages, tool calls, token usage, and FinOps cost estimation."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field


class ToolCallRequest(BaseModel):
    call_id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class LLMMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
    tool_call_id: str | None = None
    tool_name: str | None = None


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0


class LLMResponse(BaseModel):
    content: str = ""
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    model_id: str = "deterministic-v1"
    provider: str = "deterministic"


# Approximate USD per 1M tokens for FinOps telemetry
_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 5.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "claude-3-5-sonnet-latest": (3.00, 15.00),
    "deterministic-v1": (0.0, 0.0),
}


def estimate_cost_usd(model_id: str, usage: TokenUsage) -> float:
    """Estimate FinOps inference cost accounting for cached input discount (75%)."""
    in_price, out_price = _PRICING_PER_1M.get(model_id, (0.20, 0.80))
    uncached_input = max(0, usage.input_tokens - usage.cached_tokens)
    cost = (
        (uncached_input / 1_000_000) * in_price
        + (usage.cached_tokens / 1_000_000) * (in_price * 0.25)
        + (usage.output_tokens / 1_000_000) * out_price
    )
    return round(cost, 6)


class LLMProvider(Protocol):
    """Provider-agnostic interface implemented by all model adapters."""

    provider_name: str
    model_id: str

    def generate(
        self,
        messages: list[LLMMessage],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse: ...
