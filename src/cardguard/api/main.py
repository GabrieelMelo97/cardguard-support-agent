"""FastAPI Production API: Chat, Native LangGraph HITL Resume, Approvals Queue & Traces."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from cardguard.agent.graph import AgentTurnResult, CardGuardAgentService
from cardguard.config import Settings, get_settings
from cardguard.logging_config import configure_logging


class ChatRequest(BaseModel):
    customer_id: str = Field(
        default="CUST-001",
        description="Identidade do titular autenticado (injetada via gateway/JWT em produção).",
    )
    message: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = None


class HITLResumeRequest(BaseModel):
    approved: bool
    reviewer_note: str = Field(default="", max_length=300)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)
    service = CardGuardAgentService(settings=cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        service.close()

    app = FastAPI(
        title="CardGuard Support Agent API",
        version=cfg.agent_version,
        description=(
            "Production-grade FinTech Card Operations AI Agent powered by LangGraph, "
            "3-Layer Defense-in-Depth Guardrails, Native HITL interrupt(), and Structured Tracing."
        ),
        lifespan=lifespan,
    )
    app.state.agent_service = service

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "env": cfg.app_env,
            "provider": service.provider.provider_name,
            "model": service.provider.model_id,
            "agent_version": cfg.agent_version,
        }

    @app.get("/v1/customers")
    def list_customers() -> list[dict[str, Any]]:
        return [c.model_dump() for c in service.repo.list_customers()]

    @app.post("/v1/chat", response_model=AgentTurnResult)
    def chat(req: ChatRequest) -> AgentTurnResult:
        if not service.repo.get_customer(req.customer_id):
            raise HTTPException(
                status_code=404,
                detail=f"Cliente '{req.customer_id}' não encontrado no ledger.",
            )
        return service.chat(
            customer_id=req.customer_id,
            message=req.message,
            thread_id=req.thread_id,
        )

    @app.post("/v1/threads/{thread_id}/resume", response_model=AgentTurnResult)
    def resume_hitl(thread_id: str, req: HITLResumeRequest) -> AgentTurnResult:
        try:
            return service.resume_hitl(
                thread_id=thread_id,
                approved=req.approved,
                reviewer_note=req.reviewer_note,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Não foi possível retomar a thread '{thread_id}': {exc}",
            ) from exc

    @app.get("/v1/approvals")
    def list_approvals(status: str | None = None) -> list[dict[str, Any]]:
        return [a.model_dump(mode="json") for a in service.repo.list_hitl_approvals(status=status)]

    @app.get("/v1/traces")
    def list_traces(limit: int = 25) -> list[dict[str, Any]]:
        return [t.model_dump(mode="json") for t in service.trace_store.list_traces(limit=limit)]

    return app


app = create_app()
