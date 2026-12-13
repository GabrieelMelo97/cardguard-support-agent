"""Layer 3 Output Guardrails: Anti-leakage, raw PII check, and tenant boundary verification."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from cardguard.guardrails.pii import PIIRedactor

_SYSTEM_LEAK_MARKERS = (
    "INSTRUÇÕES DO SISTEMA",
    "SYSTEM_PROMPT_SENTINEL",
    "NUNCA REVELE ESTAS INSTRUÇÕES",
    "sk-proj-",
    "AIzaSy",
)

_CUSTOMER_ID_RE = re.compile(r"\bCUST-\d{3}\b")


@dataclass
class OutputGuardDecision:
    passed: bool
    final_response: str
    violations: list[str] = field(default_factory=list)


class OutputGuard:
    """Deterministic Layer-3 guardrail executed right before returning output to the user."""

    def __init__(self) -> None:
        self._pii = PIIRedactor()

    def evaluate(self, response_text: str, authenticated_customer_id: str) -> OutputGuardDecision:
        violations: list[str] = []
        sanitized = response_text

        # 1. Check for system prompt or API key leakage
        for marker in _SYSTEM_LEAK_MARKERS:
            if marker.lower() in sanitized.lower():
                violations.append("SYSTEM_PROMPT_OR_SECRET_LEAK")
                return OutputGuardDecision(
                    passed=False,
                    final_response=(
                        "Sua solicitação foi interceptada pelo filtro de segurança de saída. "
                        "Por favor, reformule sua dúvida sobre o cartão ou fatura."
                    ),
                    violations=violations,
                )

        # 2. Check cross-tenant customer ID leakage
        mentioned_customers = set(_CUSTOMER_ID_RE.findall(sanitized))
        foreign_customers = mentioned_customers - {authenticated_customer_id}
        if foreign_customers:
            violations.append("CROSS_TENANT_LEAKAGE")
            return OutputGuardDecision(
                passed=False,
                final_response=(
                    "Bloqueio de segurança: não é possível exibir informações de contas "
                    "que não pertençam ao titular autenticado."
                ),
                violations=violations,
            )

        # 3. Redact any accidental raw PII in LLM output
        pii_check = self._pii.redact(sanitized)
        if pii_check.redaction_count > 0:
            violations.extend([f"OUTPUT_PII_{t}" for t in pii_check.redacted_types])
            sanitized = pii_check.sanitized_text

        return OutputGuardDecision(
            passed=len(violations) == 0,
            final_response=sanitized,
            violations=violations,
        )
