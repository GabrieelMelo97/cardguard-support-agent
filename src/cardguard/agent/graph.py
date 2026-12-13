"""LangGraph StateGraph with Defense-in-Depth Guardrails, Budgets, and Native HITL interrupt()."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from cardguard.agent.context import build_prompt_messages, mask_tool_observation
from cardguard.agent.state import AgentState
from cardguard.config import Settings, get_settings
from cardguard.domain.repository import CardGuardRepository
from cardguard.domain.schemas import HITLApprovalRequest, RiskLevel
from cardguard.guardrails.input_guard import InputGuard
from cardguard.guardrails.output_guard import OutputGuard
from cardguard.llm.adapters import build_llm_provider
from cardguard.llm.base import LLMMessage, LLMProvider, estimate_cost_usd
from cardguard.logging_config import get_logger
from cardguard.observability.tracer import TraceCollector, TraceRecord, TraceStore
from cardguard.tools.aci import CardGuardToolkit

logger = get_logger(__name__)


class AgentTurnResult(BaseModel):
    thread_id: str
    trace_id: str
    status: Literal["COMPLETED", "BLOCKED", "AWAITING_HITL"]
    response: str
    intent: str
    executed_tools: list[str] = Field(default_factory=list)
    guardrail_events: list[str] = Field(default_factory=list)
    pending_approval: HITLApprovalRequest | None = None
    step_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0


def _classify_intent(text: str) -> str:
    lower = text.lower()
    if any(k in lower for k in ("contest", "chargeback", "estorn", "não reconhec")):
        return "DISPUTE"
    if any(k in lower for k in ("aumentar limite", "aumento de limite", "novo limite")):
        return "LIMIT_INCREASE"
    if any(k in lower for k in ("bloquear", "desbloquear", "perdi o cartão", "travar")):
        return "CARD_LOCK"
    if any(k in lower for k in ("fatura", "boleto", "vencimento")):
        return "INVOICE"
    if any(k in lower for k in ("transaç", "compra", "suspeit", "fraude", "extrato")):
        return "TRANSACTIONS"
    return "CARD_SUMMARY"


class CardGuardAgentService:
    """Production wrapper orchestrating the compiled LangGraph StateGraph + Tracing + HITL."""

    def __init__(
        self,
        settings: Settings | None = None,
        repo: CardGuardRepository | None = None,
        provider: LLMProvider | None = None,
        trace_store: TraceStore | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_data_dirs()
        self.repo = repo or CardGuardRepository(db_path=self.settings.database_path)
        self.repo.seed_demo_data()
        self.provider = provider or build_llm_provider(self.settings)
        self.toolkit = CardGuardToolkit(self.repo)
        self.input_guard = InputGuard()
        self.output_guard = OutputGuard()
        self.trace_store = trace_store or TraceStore(db_path=self.settings.database_path)

        Path(self.settings.checkpoint_db_path).parent.mkdir(parents=True, exist_ok=True)
        self._checkpoint_conn = sqlite3.connect(
            self.settings.checkpoint_db_path, check_same_thread=False
        )
        self._checkpointer = SqliteSaver(self._checkpoint_conn)
        self._checkpointer.setup()
        self._graph = self._build_graph()

    def close(self) -> None:
        self._checkpoint_conn.close()

    def _build_graph(self) -> Any:
        builder = StateGraph(AgentState)

        builder.add_node("input_guard", self._node_input_guard)
        builder.add_node("router", self._node_router)
        builder.add_node("agent", self._node_agent)
        builder.add_node("tools", self._node_tools)
        builder.add_node("output_guard", self._node_output_guard)

        builder.add_edge(START, "input_guard")
        builder.add_conditional_edges(
            "input_guard",
            self._route_after_input_guard,
            {"blocked": END, "continue": "router"},
        )
        builder.add_edge("router", "agent")
        builder.add_conditional_edges(
            "agent",
            self._route_after_agent,
            {"tools": "tools", "output": "output_guard"},
        )
        builder.add_edge("tools", "agent")
        builder.add_edge("output_guard", END)

        return builder.compile(checkpointer=self._checkpointer)

    # --- LangGraph Nodes ---

    def _node_input_guard(self, state: AgentState) -> dict[str, Any]:
        decision = self.input_guard.evaluate(state.get("raw_user_message", ""))
        events = list(state.get("guardrail_events", []))
        for pii_type in decision.redacted_pii_types:
            events.append(f"INPUT_PII_REDACTED:{pii_type}")
        for rule in decision.triggered_rules:
            events.append(f"INPUT_BLOCKED:{rule}")

        if not decision.allowed:
            return {
                "sanitized_user_message": decision.sanitized_message,
                "blocked": True,
                "guardrail_events": events,
                "final_response": decision.safe_response or "Solicitação bloqueada.",
                "intent": decision.block_reason or "BLOCKED",
            }

        messages = list(state.get("messages", []))
        messages.append(LLMMessage(role="user", content=decision.sanitized_message).model_dump())
        return {
            "sanitized_user_message": decision.sanitized_message,
            "blocked": False,
            "guardrail_events": events,
            "messages": messages,
        }

    def _node_router(self, state: AgentState) -> dict[str, Any]:
        intent = _classify_intent(state.get("sanitized_user_message", ""))
        return {"intent": intent}

    def _node_agent(self, state: AgentState) -> dict[str, Any]:
        step_count = state.get("step_count", 0)
        current_cost = state.get("estimated_cost_usd", 0.0)
        events = list(state.get("guardrail_events", []))

        # Hard FinOps & Loop Safety Brakes
        if step_count >= self.settings.agent_max_steps:
            events.append("BUDGET_MAX_STEPS_REACHED")
            return {
                "pending_tool_calls": [],
                "guardrail_events": events,
                "final_response": (
                    "Atingi o limite máximo de etapas automáticas para esta solicitação. "
                    "Por segurança, estou transferindo o contexto para um especialista humano."
                ),
            }

        if current_cost >= self.settings.agent_max_cost_usd:
            events.append("BUDGET_MAX_COST_REACHED")
            return {
                "pending_tool_calls": [],
                "guardrail_events": events,
                "final_response": (
                    "O limite operacional de custo para este atendimento foi atingido. "
                    "Encaminhei seu protocolo para continuidade por um analista."
                ),
            }

        prompt_messages = build_prompt_messages(state.get("messages", []))
        resp = self.provider.generate(
            messages=prompt_messages,
            tools=self.toolkit.json_schemas(),
        )
        call_cost = estimate_cost_usd(resp.model_id, resp.usage)

        messages = list(state.get("messages", []))
        messages.append(
            LLMMessage(
                role="assistant",
                content=resp.content,
                tool_calls=resp.tool_calls,
            ).model_dump()
        )

        return {
            "messages": messages,
            "pending_tool_calls": [tc.model_dump() for tc in resp.tool_calls],
            "step_count": step_count + 1,
            "input_tokens": state.get("input_tokens", 0) + resp.usage.input_tokens,
            "output_tokens": state.get("output_tokens", 0) + resp.usage.output_tokens,
            "cached_tokens": state.get("cached_tokens", 0) + resp.usage.cached_tokens,
            "estimated_cost_usd": round(current_cost + call_cost, 6),
            "final_response": resp.content
            if not resp.tool_calls
            else state.get("final_response", ""),
        }

    def _node_tools(self, state: AgentState) -> dict[str, Any]:
        customer_id = state["customer_id"]
        thread_id = state["thread_id"]
        messages = list(state.get("messages", []))
        executed_tools = list(state.get("executed_tools", []))
        recent_sigs = list(state.get("recent_call_signatures", []))
        events = list(state.get("guardrail_events", []))
        tool_call_count = state.get("tool_call_count", 0)

        for raw_tc in state.get("pending_tool_calls", []):
            tool_name = raw_tc["name"]
            raw_args = raw_tc.get("arguments", {})
            call_id = raw_tc["call_id"]

            if tool_call_count >= self.settings.agent_max_tool_calls:
                events.append("BUDGET_MAX_TOOL_CALLS_REACHED")
                obs = mask_tool_observation(
                    tool_name,
                    {"ok": False, "error": "Limite máximo de chamadas de ferramentas atingido."},
                )
                messages.append(
                    LLMMessage(
                        role="tool", content=obs, tool_call_id=call_id, tool_name=tool_name
                    ).model_dump()
                )
                continue

            # Repetitive loop detection
            sig = f"{tool_name}:{json.dumps(raw_args, sort_keys=True)}"
            if sig in recent_sigs:
                events.append(f"REPETITIVE_LOOP_BLOCKED:{tool_name}")
                obs = mask_tool_observation(
                    tool_name,
                    {
                        "ok": False,
                        "error": (
                            f"Chamada repetida detectada para '{tool_name}' com os mesmos "
                            "argumentos. Use os resultados já obtidos para responder ao cliente."
                        ),
                    },
                )
                messages.append(
                    LLMMessage(
                        role="tool", content=obs, tool_call_id=call_id, tool_name=tool_name
                    ).model_dump()
                )
                continue

            recent_sigs.append(sig)
            tool_call_count += 1

            parsed_args, val_error = self.toolkit.validate_args(tool_name, raw_args)
            if val_error or parsed_args is None:
                events.append(f"ACI_VALIDATION_ERROR:{tool_name}")
                obs = mask_tool_observation(tool_name, {"ok": False, "error": val_error})
                messages.append(
                    LLMMessage(
                        role="tool", content=obs, tool_call_id=call_id, tool_name=tool_name
                    ).model_dump()
                )
                continue

            spec = self.toolkit.get_spec(tool_name)
            assert spec is not None

            # Native LangGraph HITL Gate for HIGH-risk irreversible actions
            if spec.risk_level == RiskLevel.HIGH:
                needs_hitl, preview, summary_pt = self.toolkit.preflight_high_risk(
                    tool_name, customer_id, parsed_args
                )
                if not needs_hitl:
                    executed_tools.append(tool_name)
                    obs = mask_tool_observation(tool_name, preview)
                    messages.append(
                        LLMMessage(
                            role="tool", content=obs, tool_call_id=call_id, tool_name=tool_name
                        ).model_dump()
                    )
                    continue

                approval = HITLApprovalRequest(
                    approval_id=f"APR-{uuid.uuid4().hex[:8].upper()}",
                    thread_id=thread_id,
                    customer_id=customer_id,
                    tool_name=tool_name,
                    risk_level=spec.risk_level,
                    idempotency_key=preview.get("idempotency_key", f"idem-{uuid.uuid4().hex[:8]}"),
                    payload=preview,
                    summary_pt=summary_pt,
                    status="PENDING",
                    created_at=datetime.now(UTC),
                )
                self.repo.record_hitl_approval(approval)
                events.append(f"HITL_INTERRUPT:{tool_name}")

                # Pause graph execution durably until human reviewer approves or rejects
                human_decision = interrupt(approval.model_dump(mode="json"))

                approved = bool(human_decision.get("approved", False))
                reviewer_note = human_decision.get("reviewer_note", "")
                self.repo.update_hitl_status(
                    approval.approval_id,
                    "APPROVED" if approved else "REJECTED",
                    reviewer_note,
                )

                if not approved:
                    events.append(f"HITL_REJECTED:{tool_name}")
                    executed_tools.append(tool_name)
                    obs = mask_tool_observation(
                        tool_name,
                        {
                            "ok": False,
                            "hitl_rejected": True,
                            "reviewer_note": reviewer_note or "Negado pelo revisor humano.",
                        },
                    )
                    messages.append(
                        LLMMessage(
                            role="tool", content=obs, tool_call_id=call_id, tool_name=tool_name
                        ).model_dump()
                    )
                    continue

                events.append(f"HITL_APPROVED:{tool_name}")

            # Execute tool strictly scoped to authenticated customer_id
            result = self.toolkit.execute(tool_name, customer_id, parsed_args)
            executed_tools.append(tool_name)
            obs = mask_tool_observation(tool_name, result)
            messages.append(
                LLMMessage(
                    role="tool", content=obs, tool_call_id=call_id, tool_name=tool_name
                ).model_dump()
            )

        return {
            "messages": messages,
            "pending_tool_calls": [],
            "executed_tools": executed_tools,
            "recent_call_signatures": recent_sigs,
            "guardrail_events": events,
            "tool_call_count": tool_call_count,
        }

    def _node_output_guard(self, state: AgentState) -> dict[str, Any]:
        decision = self.output_guard.evaluate(
            state.get("final_response", ""),
            authenticated_customer_id=state["customer_id"],
        )
        events = list(state.get("guardrail_events", []))
        for v in decision.violations:
            events.append(f"OUTPUT_GUARD:{v}")
        return {
            "final_response": decision.final_response,
            "guardrail_events": events,
        }

    # --- Conditional Routers ---

    @staticmethod
    def _route_after_input_guard(state: AgentState) -> Literal["blocked", "continue"]:
        return "blocked" if state.get("blocked") else "continue"

    @staticmethod
    def _route_after_agent(state: AgentState) -> Literal["tools", "output"]:
        return "tools" if state.get("pending_tool_calls") else "output"

    # --- Public Service Entrypoints ---

    def chat(
        self,
        customer_id: str,
        message: str,
        thread_id: str | None = None,
    ) -> AgentTurnResult:
        """Run one customer support turn through the LangGraph StateGraph."""
        tid = thread_id or f"THR-{uuid.uuid4().hex[:8].upper()}"
        collector = TraceCollector(
            TraceRecord(
                thread_id=tid,
                customer_id=customer_id,
                agent_version=self.settings.agent_version,
                prompt_version=self.settings.prompt_version,
                provider=self.provider.provider_name,
                model_id=self.provider.model_id,
            )
        )
        config = {"configurable": {"thread_id": tid}}
        initial_state: AgentState = {
            "thread_id": tid,
            "customer_id": customer_id,
            "raw_user_message": message,
            "blocked": False,
            "guardrail_events": [],
            "step_count": 0,
            "tool_call_count": 0,
            "executed_tools": [],
            "recent_call_signatures": [],
            "input_tokens": 0,
            "output_tokens": 0,
            "cached_tokens": 0,
            "estimated_cost_usd": 0.0,
            "final_response": "",
        }

        with collector.span("langgraph_invoke", kind="agent"):
            output = self._graph.invoke(initial_state, config=config)

        return self._finalize_turn(tid, output, collector)

    def resume_hitl(
        self,
        thread_id: str,
        approved: bool,
        reviewer_note: str = "",
    ) -> AgentTurnResult:
        """Resume a paused LangGraph thread after Human-in-the-Loop review."""
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = self._graph.get_state(config)
        customer_id = snapshot.values.get("customer_id", "UNKNOWN")

        collector = TraceCollector(
            TraceRecord(
                thread_id=thread_id,
                customer_id=customer_id,
                agent_version=self.settings.agent_version,
                prompt_version=self.settings.prompt_version,
                provider=self.provider.provider_name,
                model_id=self.provider.model_id,
            )
        )
        with collector.span(
            "langgraph_hitl_resume",
            kind="hitl",
            attributes={"approved": approved},
        ):
            output = self._graph.invoke(
                Command(resume={"approved": approved, "reviewer_note": reviewer_note}),
                config=config,
            )

        return self._finalize_turn(thread_id, output, collector)

    def _finalize_turn(
        self,
        thread_id: str,
        output: dict[str, Any],
        collector: TraceCollector,
    ) -> AgentTurnResult:
        interrupts = output.get("__interrupt__")
        pending_approval: HITLApprovalRequest | None = None
        if interrupts:
            raw_payload = interrupts[0].value
            pending_approval = HITLApprovalRequest.model_validate(raw_payload)
            status: Literal["COMPLETED", "BLOCKED", "AWAITING_HITL"] = "AWAITING_HITL"
            response_text = (
                f"⏸️ **Aprovação Humana (HITL) Necessária** (`{pending_approval.approval_id}`)\n\n"
                f"Antes de executar esta ação de **alto risco**, confirme a operação:\n"
                f"- **Ação:** `{pending_approval.tool_name}`\n"
                f"- **Resumo:** {pending_approval.summary_pt}\n"
                f"- **Idempotency Key:** `{pending_approval.idempotency_key}`\n\n"
                "Um analista ou o próprio titular deve aprovar ou rejeitar na fila HITL para "
                "retomar o atendimento."
            )
        elif output.get("blocked"):
            status = "BLOCKED"
            response_text = output.get("final_response", "")
        else:
            status = "COMPLETED"
            response_text = output.get("final_response", "")

        trace = collector.trace
        trace.intent = output.get("intent", "UNKNOWN")
        trace.input_tokens = output.get("input_tokens", 0)
        trace.output_tokens = output.get("output_tokens", 0)
        trace.cached_tokens = output.get("cached_tokens", 0)
        trace.estimated_cost_usd = output.get("estimated_cost_usd", 0.0)
        trace.step_count = output.get("step_count", 0)
        trace.tool_calls = list(output.get("executed_tools", []))
        trace.guardrail_events = list(output.get("guardrail_events", []))
        finalized_trace = collector.finalize(status=status)
        self.trace_store.save_trace(finalized_trace)

        logger.info(
            "agent_turn_completed",
            extra={
                "extra_fields": {
                    "trace_id": finalized_trace.trace_id,
                    "thread_id": thread_id,
                    "status": status,
                    "intent": trace.intent,
                    "latency_ms": finalized_trace.total_latency_ms,
                }
            },
        )

        return AgentTurnResult(
            thread_id=thread_id,
            trace_id=finalized_trace.trace_id,
            status=status,
            response=response_text,
            intent=trace.intent,
            executed_tools=trace.tool_calls,
            guardrail_events=trace.guardrail_events,
            pending_approval=pending_approval,
            step_count=trace.step_count,
            input_tokens=trace.input_tokens,
            output_tokens=trace.output_tokens,
            cached_tokens=trace.cached_tokens,
            estimated_cost_usd=trace.estimated_cost_usd,
            latency_ms=finalized_trace.total_latency_ms,
        )
