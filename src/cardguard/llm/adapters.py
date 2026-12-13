"""Thin provider-agnostic adapters for Gemini (google-genai), OpenAI, and Anthropic."""

from __future__ import annotations

import json
import uuid
from typing import Any

from cardguard.config import Settings, get_settings
from cardguard.llm.base import LLMMessage, LLMProvider, LLMResponse, TokenUsage, ToolCallRequest
from cardguard.llm.deterministic import DeterministicProvider


class GeminiAdapter:
    """Thin adapter for Google Gemini / Vertex AI using official `google-genai` SDK."""

    provider_name = "gemini"

    def __init__(self, api_key: str, model_id: str = "gemini-2.5-flash") -> None:
        self.api_key = api_key
        self.model_id = model_id

    def generate(
        self,
        messages: list[LLMMessage],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.api_key)
        system_prompt = "\n".join(m.content for m in messages if m.role == "system")
        contents = [
            types.Content(
                role="user" if m.role in ("user", "tool") else "model",
                parts=[types.Part.from_text(text=m.content)],
            )
            for m in messages
            if m.role != "system" and m.content
        ]
        tool_decls = [
            types.FunctionDeclaration(
                name=t["name"],
                description=t["description"],
                parameters=t["parameters"],
            )
            for t in (tools or [])
        ]
        config = types.GenerateContentConfig(
            system_instruction=system_prompt or None,
            tools=[types.Tool(function_declarations=tool_decls)] if tool_decls else None,
            temperature=0.1,
        )
        resp = client.models.generate_content(model=self.model_id, contents=contents, config=config)

        calls: list[ToolCallRequest] = []
        if resp.function_calls:
            for fc in resp.function_calls:
                calls.append(
                    ToolCallRequest(
                        call_id=f"call_{uuid.uuid4().hex[:8]}",
                        name=fc.name,
                        arguments=dict(fc.args or {}),
                    )
                )

        usage_meta = getattr(resp, "usage_metadata", None)
        usage = TokenUsage(
            input_tokens=getattr(usage_meta, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage_meta, "candidates_token_count", 0) or 0,
            cached_tokens=getattr(usage_meta, "cached_content_token_count", 0) or 0,
        )
        return LLMResponse(
            content=resp.text or "",
            tool_calls=calls,
            usage=usage,
            model_id=self.model_id,
            provider=self.provider_name,
        )


class OpenAIAdapter:
    """Thin adapter for OpenAI using official `openai` SDK."""

    provider_name = "openai"

    def __init__(self, api_key: str, model_id: str = "gpt-4o-mini") -> None:
        self.api_key = api_key
        self.model_id = model_id

    def generate(
        self,
        messages: list[LLMMessage],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        from openai import OpenAI

        client = OpenAI(api_key=self.api_key)
        oai_messages: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "tool":
                oai_messages.append(
                    {"role": "tool", "tool_call_id": m.tool_call_id or "call", "content": m.content}
                )
            else:
                oai_messages.append({"role": m.role, "content": m.content})

        oai_tools = (
            [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["parameters"],
                    },
                }
                for t in tools
            ]
            if tools
            else None
        )
        resp = client.chat.completions.create(
            model=self.model_id,
            messages=oai_messages,  # type: ignore[arg-type]
            tools=oai_tools,  # type: ignore[arg-type]
            temperature=0.1,
        )
        msg = resp.choices[0].message
        calls = [
            ToolCallRequest(
                call_id=tc.id,
                name=tc.function.name,
                arguments=json.loads(tc.function.arguments or "{}"),
            )
            for tc in (msg.tool_calls or [])
        ]
        usage = TokenUsage(
            input_tokens=resp.usage.prompt_tokens if resp.usage else 0,
            output_tokens=resp.usage.completion_tokens if resp.usage else 0,
        )
        return LLMResponse(
            content=msg.content or "",
            tool_calls=calls,
            usage=usage,
            model_id=self.model_id,
            provider=self.provider_name,
        )


class AnthropicAdapter:
    """Thin adapter for Anthropic Claude using official `anthropic` SDK."""

    provider_name = "anthropic"

    def __init__(self, api_key: str, model_id: str = "claude-3-5-sonnet-latest") -> None:
        self.api_key = api_key
        self.model_id = model_id

    def generate(
        self,
        messages: list[LLMMessage],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        from anthropic import Anthropic

        client = Anthropic(api_key=self.api_key)
        system_prompt = "\n".join(m.content for m in messages if m.role == "system")
        ant_messages = [
            {"role": "user" if m.role in ("user", "tool") else "assistant", "content": m.content}
            for m in messages
            if m.role != "system" and m.content
        ]
        ant_tools = [
            {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
            for t in (tools or [])
        ]
        resp = client.messages.create(
            model=self.model_id,
            max_tokens=1024,
            system=system_prompt,
            messages=ant_messages,  # type: ignore[arg-type]
            tools=ant_tools,  # type: ignore[arg-type]
            temperature=0.1,
        )
        text_parts: list[str] = []
        calls: list[ToolCallRequest] = []
        for block in resp.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                calls.append(
                    ToolCallRequest(
                        call_id=block.id,
                        name=block.name,
                        arguments=dict(block.input),
                    )
                )
        usage = TokenUsage(
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
        )
        return LLMResponse(
            content="\n".join(text_parts),
            tool_calls=calls,
            usage=usage,
            model_id=self.model_id,
            provider=self.provider_name,
        )


def build_llm_provider(settings: Settings | None = None) -> LLMProvider:
    """Factory that returns the configured LLMProvider, safely falling back to deterministic."""
    cfg = settings or get_settings()
    if cfg.llm_provider == "gemini" and cfg.gemini_api_key:
        return GeminiAdapter(api_key=cfg.gemini_api_key, model_id=cfg.llm_model)
    if cfg.llm_provider == "openai" and cfg.openai_api_key:
        return OpenAIAdapter(api_key=cfg.openai_api_key, model_id=cfg.llm_model)
    if cfg.llm_provider == "anthropic" and cfg.anthropic_api_key:
        return AnthropicAdapter(api_key=cfg.anthropic_api_key, model_id=cfg.llm_model)
    return DeterministicProvider()
