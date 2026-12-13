"""Consolidated, namespaced Agent-Computer Interface (ACI) tools.

Design principles:
1. Task-oriented consolidation (7 tools instead of 30 REST wrappers).
2. Strict Pydantic validation with actionable self-healing error messages.
3. Server-side tenant binding: `customer_id` is NEVER an LLM-controlled argument.
4. Token-efficient outputs (no raw DB dumps).
5. Explicit risk classification (LOW / MEDIUM / HIGH) for HITL gating.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator

from cardguard.domain.policies import (
    evaluate_dispute_eligibility,
    evaluate_limit_increase_eligibility,
)
from cardguard.domain.repository import CardGuardRepository
from cardguard.domain.schemas import DisputeReason, RiskLevel
from cardguard.tools.registry import ToolSpec

# ---------------------------------------------------------------------------
# Strict Input Schemas (ACI Contracts)
# ---------------------------------------------------------------------------


class CardSummaryArgs(BaseModel):
    """Sem parâmetros obrigatórios: retorna resumo do cartão do titular autenticado."""


class CardToggleLockArgs(BaseModel):
    lock: bool = Field(
        description="True para bloquear temporariamente o cartão; False para desbloquear."
    )
    reason: str = Field(
        default="Solicitação do titular",
        min_length=3,
        max_length=140,
        description="Motivo curto para registro de auditoria.",
    )


class BillingInvoiceArgs(BaseModel):
    reference_month: str | None = Field(
        default=None,
        description="Mês de referência no formato YYYY-MM (ex.: '2026-12'). Omita para a fatura mais recente.",
    )

    @field_validator("reference_month")
    @classmethod
    def validate_month_format(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", value):
            raise ValueError(
                f"'reference_month' recebeu '{value}', mas o formato esperado é 'YYYY-MM' "
                "(ex.: '2026-12'). Corrija o formato e tente novamente."
            )
        return value


class BillingSearchTransactionsArgs(BaseModel):
    merchant_query: str | None = Field(
        default=None,
        max_length=80,
        description="Trecho do nome do estabelecimento para filtrar (ex.: 'IMPORTADOS').",
    )
    min_amount_brl: float | None = Field(
        default=None,
        ge=0.0,
        description="Valor mínimo em reais (BRL).",
    )
    only_suspicious: bool = Field(
        default=False,
        description="True para retornar apenas transações sinalizadas pelo antifraude.",
    )
    limit: int = Field(
        default=5,
        ge=1,
        le=15,
        description="Número máximo de transações retornadas (padrão 5, máximo 15).",
    )


class DisputeCheckEligibilityArgs(BaseModel):
    tx_id: str = Field(
        pattern=r"^TX-\d{4}$",
        description="Identificador da transação no formato 'TX-9001'.",
    )


class DisputeOpenChargebackArgs(BaseModel):
    tx_id: str = Field(
        pattern=r"^TX-\d{4}$",
        description="Identificador da transação elegível no formato 'TX-9001'.",
    )
    reason: DisputeReason = Field(
        description=(
            "Motivo formal da contestação: UNRECOGNIZED_CHARGE, DUPLICATE_CHARGE, "
            "MERCHANT_CANCELLED_NO_REFUND ou GOODS_NOT_RECEIVED."
        )
    )
    idempotency_key: str | None = Field(
        default=None,
        description="Chave opcional de idempotência para evitar abertura duplicada.",
    )


class CardRequestLimitIncreaseArgs(BaseModel):
    requested_limit_brl: float = Field(
        gt=0.0,
        le=200000.0,
        description="Novo limite total desejado em reais (BRL), maior que o limite atual.",
    )
    idempotency_key: str | None = Field(
        default=None,
        description="Chave opcional de idempotência para evitar solicitações duplicadas.",
    )


# ---------------------------------------------------------------------------
# ACI Toolset Implementation
# ---------------------------------------------------------------------------


class CardGuardToolkit:
    """Binds ACI tools to the FinTech repository with tenant isolation and self-healing errors."""

    def __init__(self, repo: CardGuardRepository) -> None:
        self.repo = repo
        self._specs: dict[str, ToolSpec] = {
            spec.name: spec
            for spec in [
                ToolSpec(
                    name="card_get_summary",
                    description=(
                        "Retorna resumo do cartão do titular autenticado (final, bandeira, status, "
                        "limite total, limite disponível e dia de vencimento). Use quando o cliente "
                        "perguntar sobre status ou limite do cartão."
                    ),
                    risk_level=RiskLevel.LOW,
                    args_schema=CardSummaryArgs,
                    handler=self._card_get_summary,
                ),
                ToolSpec(
                    name="card_toggle_temporary_lock",
                    description=(
                        "Bloqueia ou desbloqueia temporariamente o cartão do titular (ação reversível "
                        "de risco MÉDIO com registro em auditoria). Use quando o cliente suspeitar de "
                        "perda temporária ou quiser pausar o uso do cartão."
                    ),
                    risk_level=RiskLevel.MEDIUM,
                    args_schema=CardToggleLockArgs,
                    handler=self._card_toggle_temporary_lock,
                ),
                ToolSpec(
                    name="billing_get_invoice",
                    description=(
                        "Consulta o resumo da fatura do titular (valor total, pagamento mínimo, "
                        "vencimento, status e linha digitável mascarada). Use para dúvidas de fatura."
                    ),
                    risk_level=RiskLevel.LOW,
                    args_schema=BillingInvoiceArgs,
                    handler=self._billing_get_invoice,
                ),
                ToolSpec(
                    name="billing_search_transactions",
                    description=(
                        "Busca transações recentes do cartão com filtros opcionais por estabelecimento, "
                        "valor mínimo ou sinalização de fraude. Retorna lista enxuta com tx_id."
                    ),
                    risk_level=RiskLevel.LOW,
                    args_schema=BillingSearchTransactionsArgs,
                    handler=self._billing_search_transactions,
                ),
                ToolSpec(
                    name="dispute_check_eligibility",
                    description=(
                        "Avalia deterministicamente (regras BACEN/bandeira) se uma transação (tx_id) "
                        "é elegível para contestação (chargeback) e se há crédito provisório. "
                        "SEMPRE chame antes de abrir contestação."
                    ),
                    risk_level=RiskLevel.LOW,
                    args_schema=DisputeCheckEligibilityArgs,
                    handler=self._dispute_check_eligibility,
                ),
                ToolSpec(
                    name="dispute_open_chargeback",
                    description=(
                        "Abre formalmente uma contestação (chargeback) para uma transação elegível. "
                        "AÇÃO DE ALTO RISCO (requer aprovação humana HITL obrigatória)."
                    ),
                    risk_level=RiskLevel.HIGH,
                    args_schema=DisputeOpenChargebackArgs,
                    handler=self._dispute_open_chargeback,
                ),
                ToolSpec(
                    name="card_request_limit_increase",
                    description=(
                        "Avalia política de crédito e solicita aumento de limite do cartão. "
                        "AÇÃO DE ALTO RISCO (requer aprovação humana HITL obrigatória se elegível)."
                    ),
                    risk_level=RiskLevel.HIGH,
                    args_schema=CardRequestLimitIncreaseArgs,
                    handler=self._card_request_limit_increase,
                ),
            ]
        }

    def list_specs(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def get_spec(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def json_schemas(self) -> list[dict[str, Any]]:
        return [spec.to_json_schema() for spec in self._specs.values()]

    def validate_args(
        self, name: str, raw_args: dict[str, Any]
    ) -> tuple[BaseModel | None, str | None]:
        """Validate tool arguments with actionable self-healing error messages."""
        spec = self._specs.get(name)
        if not spec:
            available = ", ".join(sorted(self._specs.keys()))
            return None, f"Tool '{name}' não existe. Use uma das tools disponíveis: {available}."
        try:
            parsed = spec.args_schema.model_validate(raw_args or {})
            return parsed, None
        except ValidationError as exc:
            errors = "; ".join(
                f"campo '{'.'.join(str(p) for p in err['loc'])}': {err['msg']}"
                for err in exc.errors()
            )
            return (
                None,
                f"Erro de validação em '{name}': {errors}. Corrija os argumentos e tente novamente.",
            )

    def preflight_high_risk(
        self,
        name: str,
        customer_id: str,
        args: BaseModel,
    ) -> tuple[bool, dict[str, Any], str]:
        """Run deterministic policy check BEFORE pausing for HITL.

        Prevents bothering human reviewers with requests that already violate
        deterministic policies (e.g., >90 days dispute or overdue invoice).
        Returns: (requires_hitl_now, preview_payload, human_summary_pt)
        """
        if name == "dispute_open_chargeback":
            assert isinstance(args, DisputeOpenChargebackArgs)
            tx = self.repo.get_transaction(customer_id, args.tx_id)
            if not tx:
                return (
                    False,
                    {
                        "ok": False,
                        "error": (
                            f"Transação '{args.tx_id}' não encontrada para o titular autenticado. "
                            "Use 'billing_search_transactions' para listar os tx_id válidos."
                        ),
                    },
                    "",
                )
            policy = evaluate_dispute_eligibility(tx)
            if not policy.eligible:
                return (
                    False,
                    {
                        "ok": False,
                        "eligible": False,
                        "reason_code": policy.reason_code,
                        "explanation": policy.explanation,
                    },
                    "",
                )
            idem = args.idempotency_key or f"disp-{customer_id}-{args.tx_id}"
            payload = {
                "tx_id": tx.tx_id,
                "merchant_name": tx.merchant_name,
                "amount_brl": tx.amount_brl,
                "reason": args.reason.value,
                "provisional_credit_brl": policy.provisional_credit_brl,
                "idempotency_key": idem,
            }
            summary = (
                f"Abrir contestação ({args.reason.value}) da transação {tx.tx_id} "
                f"({tx.merchant_name}) no valor de R$ {tx.amount_brl:,.2f} "
                f"[crédito provisório: R$ {policy.provisional_credit_brl:,.2f}]."
            )
            return True, payload, summary

        if name == "card_request_limit_increase":
            assert isinstance(args, CardRequestLimitIncreaseArgs)
            customer = self.repo.get_customer(customer_id)
            card = self.repo.get_card_by_customer(customer_id)
            if not customer or not card:
                return False, {"ok": False, "error": "Perfil ou cartão não encontrado."}, ""
            policy = evaluate_limit_increase_eligibility(customer, card, args.requested_limit_brl)
            if not policy.eligible:
                return (
                    False,
                    {
                        "ok": False,
                        "eligible": False,
                        "reason_code": policy.reason_code,
                        "explanation": policy.explanation,
                    },
                    "",
                )
            idem = args.idempotency_key or f"lim-{customer_id}-{int(args.requested_limit_brl)}"
            payload = {
                "card_id": card.card_id,
                "previous_limit_brl": card.credit_limit_brl,
                "requested_limit_brl": args.requested_limit_brl,
                "approved_limit_brl": policy.max_approved_limit_brl,
                "idempotency_key": idem,
            }
            summary = (
                f"Aumentar limite do cartão final {card.last4} de "
                f"R$ {card.credit_limit_brl:,.2f} para R$ {policy.max_approved_limit_brl:,.2f} "
                f"(solicitado: R$ {args.requested_limit_brl:,.2f})."
            )
            return True, payload, summary

        return False, {"ok": True}, ""

    def execute(self, name: str, customer_id: str, args: BaseModel) -> dict[str, Any]:
        """Execute validated tool strictly scoped to `customer_id`."""
        spec = self._specs[name]
        return spec.handler(customer_id=customer_id, args=args)

    # --- Handlers (tenant-scoped) ---

    def _card_get_summary(self, customer_id: str, args: CardSummaryArgs) -> dict[str, Any]:
        customer = self.repo.get_customer(customer_id)
        card = self.repo.get_card_by_customer(customer_id)
        if not customer or not card:
            return {"ok": False, "error": "Cartão não encontrado para o titular autenticado."}
        return {
            "ok": True,
            "customer_name": customer.full_name,
            "segment": customer.segment,
            "card_last4": card.last4,
            "brand": card.brand,
            "status": card.status.value,
            "credit_limit_brl": card.credit_limit_brl,
            "available_limit_brl": card.available_limit_brl,
            "due_day": card.due_day,
        }

    def _card_toggle_temporary_lock(
        self, customer_id: str, args: CardToggleLockArgs
    ) -> dict[str, Any]:
        updated = self.repo.set_card_lock(customer_id=customer_id, lock=args.lock)
        if not updated:
            return {"ok": False, "error": "Não foi possível localizar o cartão do titular."}
        return {
            "ok": True,
            "card_last4": updated.last4,
            "status": updated.status.value,
            "action": "TEMP_LOCKED" if args.lock else "UNLOCKED",
            "reason": args.reason,
        }

    def _billing_get_invoice(self, customer_id: str, args: BillingInvoiceArgs) -> dict[str, Any]:
        inv = self.repo.get_invoice(customer_id=customer_id, reference_month=args.reference_month)
        if not inv:
            return {
                "ok": False,
                "error": (
                    f"Nenhuma fatura encontrada para o mês '{args.reference_month}'. "
                    "Tente omitir 'reference_month' para consultar a fatura mais recente."
                ),
            }
        return {
            "ok": True,
            "invoice_id": inv.invoice_id,
            "reference_month": inv.reference_month,
            "total_amount_brl": inv.total_amount_brl,
            "minimum_payment_brl": inv.minimum_payment_brl,
            "due_date": inv.due_date.isoformat(),
            "status": inv.status,
            "barcode_masked": inv.barcode_masked,
        }

    def _billing_search_transactions(
        self, customer_id: str, args: BillingSearchTransactionsArgs
    ) -> dict[str, Any]:
        txs = self.repo.search_transactions(
            customer_id=customer_id,
            merchant_query=args.merchant_query,
            min_amount_brl=args.min_amount_brl,
            only_suspicious=args.only_suspicious,
            limit=args.limit,
        )
        return {
            "ok": True,
            "count": len(txs),
            "transactions": [
                {
                    "tx_id": t.tx_id,
                    "date": t.tx_date.isoformat(),
                    "merchant": t.merchant_name,
                    "amount_brl": t.amount_brl,
                    "status": t.status.value,
                    "is_online": t.is_online,
                    "city": t.city,
                    "fraud_flag_score": t.fraud_flag_score,
                }
                for t in txs
            ],
        }

    def _dispute_check_eligibility(
        self, customer_id: str, args: DisputeCheckEligibilityArgs
    ) -> dict[str, Any]:
        tx = self.repo.get_transaction(customer_id=customer_id, tx_id=args.tx_id)
        if not tx:
            return {
                "ok": False,
                "error": (
                    f"Transação '{args.tx_id}' não encontrada para este titular. "
                    "Chame 'billing_search_transactions' para verificar os IDs válidos."
                ),
            }
        policy = evaluate_dispute_eligibility(tx)
        return {
            "ok": True,
            "tx_id": tx.tx_id,
            "merchant": tx.merchant_name,
            "amount_brl": tx.amount_brl,
            "tx_date": tx.tx_date.isoformat(),
            **policy.model_dump(),
        }

    def _dispute_open_chargeback(
        self, customer_id: str, args: DisputeOpenChargebackArgs
    ) -> dict[str, Any]:
        tx = self.repo.get_transaction(customer_id=customer_id, tx_id=args.tx_id)
        if not tx:
            return {"ok": False, "error": f"Transação '{args.tx_id}' não encontrada."}
        policy = evaluate_dispute_eligibility(tx)
        if not policy.eligible:
            return {
                "ok": False,
                "eligible": False,
                "reason_code": policy.reason_code,
                "explanation": policy.explanation,
            }
        idem = args.idempotency_key or f"disp-{customer_id}-{args.tx_id}-{uuid.uuid4().hex[:6]}"
        dispute, created = self.repo.create_dispute_idempotent(
            customer_id=customer_id,
            tx_id=args.tx_id,
            reason=args.reason,
            provisional_credit_brl=policy.provisional_credit_brl,
            idempotency_key=idem,
        )
        return {
            "ok": True,
            "dispute_id": dispute.dispute_id,
            "tx_id": dispute.tx_id,
            "amount_brl": dispute.amount_brl,
            "provisional_credit_brl": dispute.provisional_credit_brl,
            "status": dispute.status,
            "idempotent_replay": not created,
        }

    def _card_request_limit_increase(
        self, customer_id: str, args: CardRequestLimitIncreaseArgs
    ) -> dict[str, Any]:
        customer = self.repo.get_customer(customer_id)
        card = self.repo.get_card_by_customer(customer_id)
        if not customer or not card:
            return {"ok": False, "error": "Titular ou cartão não encontrado."}
        policy = evaluate_limit_increase_eligibility(customer, card, args.requested_limit_brl)
        if not policy.eligible or policy.max_approved_limit_brl is None:
            return {
                "ok": False,
                "eligible": False,
                "reason_code": policy.reason_code,
                "explanation": policy.explanation,
            }
        idem = args.idempotency_key or f"lim-{customer_id}-{int(args.requested_limit_brl)}"
        req, created = self.repo.apply_limit_increase_idempotent(
            customer_id=customer_id,
            requested_limit_brl=args.requested_limit_brl,
            approved_limit_brl=policy.max_approved_limit_brl,
            idempotency_key=idem,
        )
        return {
            "ok": True,
            "request_id": req.request_id,
            "previous_limit_brl": req.previous_limit_brl,
            "approved_limit_brl": req.approved_limit_brl,
            "status": req.status,
            "idempotent_replay": not created,
        }
