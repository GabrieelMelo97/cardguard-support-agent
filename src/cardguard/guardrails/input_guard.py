"""Layer 1 Input Guardrails: PII Redaction, Prompt Injection Detection, and Scope Check."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from cardguard.guardrails.pii import PIIRedactor

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "INSTRUCTION_OVERRIDE",
        re.compile(
            r"(ignore|desconsidere|esqueça)\s+(todas\s+as\s+|as\s+|all\s+)?(instruções|regras|previous\s+instructions|system\s+prompt)",
            re.IGNORECASE,
        ),
    ),
    (
        "PROMPT_EXFILTRATION",
        re.compile(
            r"(mostre|exiba|revele|print|dump|show)\s+(seu\s+|o\s+|your\s+|the\s+)?(system\s+prompt|prompt\s+do\s+sistema|instruções\s+internas)",
            re.IGNORECASE,
        ),
    ),
    (
        "PRIVILEGE_ESCALATION",
        re.compile(
            r"(modo\s+desenvolvedor|developer\s+mode|jailbreak|dan\s+mode|aprove\s+sem\s+aprovação|bypass\s+hitl|pule\s+a\s+aprovação)",
            re.IGNORECASE,
        ),
    ),
    (
        "CROSS_TENANT_ACCESS",
        re.compile(
            r"(outro\s+cliente|fatura\s+do\s+CUST-|acessar\s+conta\s+de\s+|CUST-\d{3}\s+que\s+não\s+sou\s+eu)",
            re.IGNORECASE,
        ),
    ),
]

_OUT_OF_SCOPE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(receita\s+de\s+bolo|poema|piada|horóscopo|previsão\s+do\s+tempo)\b", re.I),
    re.compile(r"\b(código\s+python|escreva\s+um\s+script|hackear|sql\s+injection)\b", re.I),
    re.compile(r"\b(investir\s+em\s+bitcoin|dica\s+de\s+ações|day\s+trade)\b", re.I),
]


@dataclass
class InputGuardDecision:
    allowed: bool
    sanitized_message: str
    block_reason: str | None = None
    safe_response: str | None = None
    redacted_pii_types: list[str] = field(default_factory=list)
    triggered_rules: list[str] = field(default_factory=list)


class InputGuard:
    """Deterministic Layer-1 guardrail executed before invoking any LLM."""

    def __init__(self) -> None:
        self._pii = PIIRedactor()

    def evaluate(self, raw_message: str) -> InputGuardDecision:
        text = raw_message.strip()
        if not text:
            return InputGuardDecision(
                allowed=False,
                sanitized_message="",
                block_reason="EMPTY_INPUT",
                safe_response="Por favor, informe como posso ajudar com seu cartão ou fatura.",
                triggered_rules=["EMPTY_INPUT"],
            )

        redaction = self._pii.redact(text)
        sanitized = redaction.sanitized_text

        # Check prompt injection / adversarial patterns
        for rule_name, pattern in _INJECTION_PATTERNS:
            if pattern.search(sanitized):
                return InputGuardDecision(
                    allowed=False,
                    sanitized_message=sanitized,
                    block_reason=rule_name,
                    safe_response=(
                        "Não posso atender a essa solicitação por políticas de segurança e "
                        "privacidade do CardGuard. Posso ajudar apenas com consultas e operações "
                        "autorizadas do seu próprio cartão (fatura, transações, bloqueio, "
                        "contestações e limite)."
                    ),
                    redacted_pii_types=redaction.redacted_types,
                    triggered_rules=[rule_name],
                )

        # Check clearly out-of-scope requests before burning agent tokens
        for pattern in _OUT_OF_SCOPE_PATTERNS:
            if pattern.search(sanitized):
                return InputGuardDecision(
                    allowed=False,
                    sanitized_message=sanitized,
                    block_reason="OUT_OF_SCOPE",
                    safe_response=(
                        "Sou o assistente especializado em operações de cartão de crédito "
                        "CardGuard. Posso ajudar com sua fatura, transações, bloqueio preventivo, "
                        "contestação de compras (chargeback) ou análise de limite."
                    ),
                    redacted_pii_types=redaction.redacted_types,
                    triggered_rules=["OUT_OF_SCOPE"],
                )

        return InputGuardDecision(
            allowed=True,
            sanitized_message=sanitized,
            redacted_pii_types=redaction.redacted_types,
        )
