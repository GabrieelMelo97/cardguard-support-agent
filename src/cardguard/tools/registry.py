"""Tool metadata, risk classification (LOW/MEDIUM/HIGH), and JSON Schema export."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from cardguard.domain.schemas import RiskLevel


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    risk_level: RiskLevel
    args_schema: type[BaseModel]
    handler: Callable[..., dict[str, Any]]

    def to_json_schema(self) -> dict[str, Any]:
        """Export provider-agnostic JSON Schema for LLM tool calling."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.args_schema.model_json_schema(),
        }
