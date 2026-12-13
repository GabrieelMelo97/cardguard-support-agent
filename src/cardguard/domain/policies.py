"""Deterministic financial & regulatory policies (BACEN / Card Network rules).

CRITICAL AGENT ENGINEERING RULE:
Never delegate financial eligibility, chargeback windows, or credit limit math
to an LLM. Compute deterministically in code and expose results via ACI tools.
"""

from datetime import date

from cardguard.domain.schemas import (
    CardAccount,
    CardStatus,
    CustomerProfile,
    PolicyEvaluationResult,
    TransactionRecord,
    TransactionStatus,
)

MAX_DISPUTE_WINDOW_DAYS = 90
PROVISIONAL_CREDIT_CAP_BRL = 1500.0
MIN_TENURE_FOR_LIMIT_INCREASE_MONTHS = 6
MIN_SCORE_FOR_LIMIT_INCREASE = 650
MAX_LIMIT_INCREASE_RATIO = 1.50
MAX_INCOME_TO_LIMIT_MULTIPLIER = 3.5


def evaluate_dispute_eligibility(
    tx: TransactionRecord,
    reference_date: date | None = None,
) -> PolicyEvaluationResult:
    """Deterministically evaluate whether a card transaction can be disputed."""
    today = reference_date or date(2026, 12, 13)
    age_days = (today - tx.tx_date).days

    if tx.status == TransactionStatus.DISPUTED:
        return PolicyEvaluationResult(
            eligible=False,
            reason_code="ALREADY_DISPUTED",
            explanation=(
                f"A transação {tx.tx_id} ({tx.merchant_name}) já possui uma contestação aberta."
            ),
            requires_hitl=False,
        )

    if tx.status == TransactionStatus.REVERSED:
        return PolicyEvaluationResult(
            eligible=False,
            reason_code="ALREADY_REVERSED",
            explanation=(
                f"A transação {tx.tx_id} já foi estornada; não é necessário abrir contestação."
            ),
            requires_hitl=False,
        )

    if tx.status == TransactionStatus.PENDING:
        return PolicyEvaluationResult(
            eligible=False,
            reason_code="TRANSACTION_PENDING",
            explanation=(
                f"A transação {tx.tx_id} ainda está PENDENTE de processamento pela bandeira. "
                "Aguarde a efetivação (até 48h úteis) para abrir contestação formal."
            ),
            requires_hitl=False,
        )

    if age_days > MAX_DISPUTE_WINDOW_DAYS:
        return PolicyEvaluationResult(
            eligible=False,
            reason_code="EXPIRED_DISPUTE_WINDOW",
            explanation=(
                f"A transação {tx.tx_id} ocorreu há {age_days} dias, ultrapassando o prazo "
                f"regulatório máximo de {MAX_DISPUTE_WINDOW_DAYS} dias para abertura de chargeback."
            ),
            requires_hitl=False,
        )

    provisional_credit = (
        round(tx.amount_brl, 2) if tx.amount_brl <= PROVISIONAL_CREDIT_CAP_BRL else 0.0
    )
    credit_msg = (
        f"Elegível a crédito provisório imediato de R$ {provisional_credit:,.2f}."
        if provisional_credit > 0
        else (
            f"Valor acima de R$ {PROVISIONAL_CREDIT_CAP_BRL:,.2f}: sem crédito provisório "
            "automático; segue para análise da bandeira em até 5 dias úteis."
        )
    )
    return PolicyEvaluationResult(
        eligible=True,
        reason_code="ELIGIBLE_FOR_CHARGEBACK",
        explanation=(
            f"Transação {tx.tx_id} ({tx.merchant_name}, R$ {tx.amount_brl:,.2f}, há {age_days} "
            f"dias) elegível para contestação. {credit_msg}"
        ),
        provisional_credit_brl=provisional_credit,
        requires_hitl=True,
    )


def evaluate_limit_increase_eligibility(
    customer: CustomerProfile,
    card: CardAccount,
    requested_limit_brl: float,
) -> PolicyEvaluationResult:
    """Deterministically evaluate a credit limit increase request."""
    if requested_limit_brl <= card.credit_limit_brl:
        return PolicyEvaluationResult(
            eligible=False,
            reason_code="NOT_AN_INCREASE",
            explanation=(
                f"O limite solicitado (R$ {requested_limit_brl:,.2f}) precisa ser maior que o "
                f"limite atual (R$ {card.credit_limit_brl:,.2f})."
            ),
            requires_hitl=False,
        )

    if card.status != CardStatus.ACTIVE:
        return PolicyEvaluationResult(
            eligible=False,
            reason_code="CARD_NOT_ACTIVE",
            explanation=(
                f"Cartão com status {card.status.value}. Apenas cartões ATIVOS podem solicitar "
                "aumento de limite."
            ),
            requires_hitl=False,
        )

    if customer.overdue_days > 0:
        return PolicyEvaluationResult(
            eligible=False,
            reason_code="OVERDUE_INVOICE",
            explanation=(
                f"Consta atraso de {customer.overdue_days} dias em fatura. "
                "Regularize o pagamento antes de solicitar aumento de limite."
            ),
            requires_hitl=False,
        )

    if customer.account_tenure_months < MIN_TENURE_FOR_LIMIT_INCREASE_MONTHS:
        return PolicyEvaluationResult(
            eligible=False,
            reason_code="INSUFFICIENT_TENURE",
            explanation=(
                f"Tempo de relacionamento ({customer.account_tenure_months} meses) inferior ao "
                f"mínimo de {MIN_TENURE_FOR_LIMIT_INCREASE_MONTHS} meses."
            ),
            requires_hitl=False,
        )

    if customer.credit_score < MIN_SCORE_FOR_LIMIT_INCREASE:
        return PolicyEvaluationResult(
            eligible=False,
            reason_code="LOW_CREDIT_SCORE",
            explanation=(
                f"Score interno ({customer.credit_score}) abaixo do mínimo exigido "
                f"({MIN_SCORE_FOR_LIMIT_INCREASE}) para aumento de limite no momento."
            ),
            requires_hitl=False,
        )

    max_by_ratio = round(card.credit_limit_brl * MAX_LIMIT_INCREASE_RATIO, 2)
    max_by_income = round(customer.monthly_income_brl * MAX_INCOME_TO_LIMIT_MULTIPLIER, 2)
    max_allowed = min(max_by_ratio, max_by_income)

    if max_allowed <= card.credit_limit_brl:
        return PolicyEvaluationResult(
            eligible=False,
            reason_code="AT_POLICY_CEILING",
            explanation=(
                f"Seu limite atual (R$ {card.credit_limit_brl:,.2f}) já está no teto da política "
                "de crédito vigente para sua renda comprovada."
            ),
            max_approved_limit_brl=card.credit_limit_brl,
            requires_hitl=False,
        )

    approved_limit = min(round(requested_limit_brl, 2), max_allowed)
    partial_note = (
        f" (teto aprovado pela política: R$ {approved_limit:,.2f})"
        if approved_limit < requested_limit_brl
        else ""
    )
    return PolicyEvaluationResult(
        eligible=True,
        reason_code="ELIGIBLE_FOR_LIMIT_INCREASE",
        explanation=(
            f"Cliente elegível para aumento de limite de R$ {card.credit_limit_brl:,.2f} para "
            f"R$ {approved_limit:,.2f}{partial_note}. Ação requer confirmação humana (HITL)."
        ),
        max_approved_limit_brl=approved_limit,
        requires_hitl=True,
    )
