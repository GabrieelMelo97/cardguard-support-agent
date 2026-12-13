"""End-to-end tests for LangGraph StateGraph, native HITL interrupt()/resume, and Context Engineering."""

from cardguard.agent.context import build_prompt_messages, mask_tool_observation
from cardguard.agent.graph import CardGuardAgentService


def test_hitl_dispute_pause_and_approve_resume(agent_service: CardGuardAgentService) -> None:
    # Step 1: User asks to open chargeback -> LangGraph MUST pause via interrupt()
    turn1 = agent_service.chat(
        customer_id="CUST-001",
        message="Quero abrir contestação da compra TX-9001.",
        thread_id="THR-HITL-APPROVE",
    )
    assert turn1.status == "AWAITING_HITL"
    assert turn1.pending_approval is not None
    assert turn1.pending_approval.tool_name == "dispute_open_chargeback"
    assert turn1.pending_approval.status == "PENDING"

    # Transaction must NOT be disputed yet before human approval
    tx_before = agent_service.repo.get_transaction("CUST-001", "TX-9001")
    assert tx_before is not None
    assert tx_before.status.value == "POSTED"

    # Step 2: Human approves -> LangGraph resumes from SQLite checkpoint and executes tool
    turn2 = agent_service.resume_hitl(
        thread_id="THR-HITL-APPROVE",
        approved=True,
        reviewer_note="Titular confirmou fraude por biometria.",
    )
    assert turn2.status == "COMPLETED"
    assert "Contestação aberta com sucesso" in turn2.response
    assert "890.00" in turn2.response

    tx_after = agent_service.repo.get_transaction("CUST-001", "TX-9001")
    assert tx_after is not None
    assert tx_after.status.value == "DISPUTED"


def test_hitl_limit_increase_pause_and_reject_resume(agent_service: CardGuardAgentService) -> None:
    turn1 = agent_service.chat(
        customer_id="CUST-001",
        message="Quero aumentar limite do meu cartão para R$ 20.000.",
        thread_id="THR-HITL-REJECT",
    )
    assert turn1.status == "AWAITING_HITL"
    assert turn1.pending_approval is not None
    assert turn1.pending_approval.tool_name == "card_request_limit_increase"

    turn2 = agent_service.resume_hitl(
        thread_id="THR-HITL-REJECT",
        approved=False,
        reviewer_note="Comprovante de renda pendente de atualização.",
    )
    assert turn2.status == "COMPLETED"
    assert "não foi efetivada" in turn2.response

    # Credit limit must remain unchanged at 15000.0
    card = agent_service.repo.get_card_by_customer("CUST-001")
    assert card is not None
    assert card.credit_limit_brl == 15000.0


def test_context_engineering_observation_masking_and_compaction() -> None:
    huge = {"rows": ["x" * 200 for _ in range(30)]}
    masked = mask_tool_observation("billing_search_transactions", huge)
    assert "OBSERVATION_MASKED" in masked

    many_msgs = [{"role": "user", "content": f"msg {i}"} for i in range(20)]
    built = build_prompt_messages(many_msgs)
    assert built[0].role == "system"
    assert "CONTEXT_COMPACTED" in built[1].content
    assert len(built) == 14  # system + compaction note + 12 recent messages
