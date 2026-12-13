"""Day-1 Structured Observability: Traces, Spans, Token Accounting, and FinOps Cost."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from cardguard.config import get_settings


class SpanRecord(BaseModel):
    span_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str
    kind: str  # guardrail | router | llm | tool | hitl
    latency_ms: float
    status: str = "OK"
    attributes: dict[str, Any] = Field(default_factory=dict)


class TraceRecord(BaseModel):
    trace_id: str = Field(default_factory=lambda: f"TRC-{uuid.uuid4().hex[:10].upper()}")
    thread_id: str
    customer_id: str
    agent_version: str
    prompt_version: str
    provider: str
    model_id: str
    intent: str = "UNKNOWN"
    status: str = "COMPLETED"  # COMPLETED | BLOCKED | AWAITING_HITL | ERROR
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    estimated_cost_usd: float = 0.0
    total_latency_ms: float = 0.0
    step_count: int = 0
    tool_calls: list[str] = Field(default_factory=list)
    guardrail_events: list[str] = Field(default_factory=list)
    spans: list[SpanRecord] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TraceStore:
    """Persists OpenTelemetry-compatible agent traces to SQLite (Cloud Trace/BQ parity)."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or get_settings().database_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_traces (
                    trace_id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    def save_trace(self, trace: TraceRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_traces
                (trace_id, thread_id, customer_id, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    trace.trace_id,
                    trace.thread_id,
                    trace.customer_id,
                    trace.model_dump_json(),
                    trace.created_at.isoformat(),
                ),
            )

    def list_traces(self, limit: int = 30) -> list[TraceRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM agent_traces ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [TraceRecord.model_validate(json.loads(r["payload_json"])) for r in rows]


class TraceCollector:
    """In-memory collector for spans during a single agent invocation."""

    def __init__(self, trace: TraceRecord) -> None:
        self.trace = trace
        self._start = time.perf_counter()

    @contextmanager
    def span(
        self,
        name: str,
        kind: str,
        attributes: dict[str, Any] | None = None,
    ) -> Iterator[dict[str, Any]]:
        attrs: dict[str, Any] = dict(attributes or {})
        t0 = time.perf_counter()
        status = "OK"
        try:
            yield attrs
        except Exception as exc:
            status = "ERROR"
            attrs["error"] = str(exc)
            raise
        finally:
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            self.trace.spans.append(
                SpanRecord(
                    name=name,
                    kind=kind,
                    latency_ms=elapsed_ms,
                    status=status,
                    attributes=attrs,
                )
            )

    def finalize(self, status: str) -> TraceRecord:
        self.trace.status = status
        self.trace.total_latency_ms = round((time.perf_counter() - self._start) * 1000, 2)
        return self.trace
