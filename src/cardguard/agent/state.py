"""LangGraph durable AgentState definition."""

from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    thread_id: str
    customer_id: str
    raw_user_message: str
    sanitized_user_message: str
    intent: str
    messages: list[dict[str, Any]]
    pending_tool_calls: list[dict[str, Any]]
    blocked: bool
    guardrail_events: list[str]
    step_count: int
    tool_call_count: int
    executed_tools: list[str]
    recent_call_signatures: list[str]
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    estimated_cost_usd: float
    final_response: str
