"""LGPD / PCI-DSS edge PII redactor and pseudonymizer.

Masks CPF, credit card PANs (13-19 digits), emails, and Brazilian phone numbers
BEFORE any user text is sent to an LLM provider or persisted in traces.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# CPF: 123.456.789-01 or 12345678901 (11 consecutive digits not preceded/followed by digit)
_CPF_RE = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b|\b(?<!\d)\d{11}(?!\d)\b")

# Card PAN: 13 to 19 digits with optional spaces or hyphens
_PAN_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")

# Email
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Phone (BR formats like (11) 98765-4321 or +55 11 98765-4321)
_PHONE_RE = re.compile(r"(?:\+?55\s?)?\(?\d{2}\)?\s?9\d{4}-?\d{4}\b")


@dataclass
class RedactionResult:
    sanitized_text: str
    redacted_types: list[str] = field(default_factory=list)
    redaction_count: int = 0


class PIIRedactor:
    """Deterministic edge redactor for sensitive FinTech PII."""

    def redact(self, text: str) -> RedactionResult:
        redacted_types: list[str] = []
        count = 0
        current = text

        def _replace(pattern: re.Pattern[str], token: str, label: str) -> None:
            nonlocal current, count
            matches = list(pattern.finditer(current))
            if matches:
                # For PAN, avoid matching short sequences that aren't 13-19 digits
                if label == "CARD_PAN":
                    valid = [m for m in matches if 13 <= len(re.sub(r"\D", "", m.group(0))) <= 19]
                    if not valid:
                        return
                    for m in reversed(valid):
                        current = current[: m.start()] + token + current[m.end() :]
                        count += 1
                    redacted_types.append(label)
                    return

                current, n = pattern.subn(token, current)
                if n > 0:
                    count += n
                    redacted_types.append(label)

        # Order matters: PAN (13-19 digits) before CPF (11 digits) and phone
        _replace(_PAN_RE, "[CARD_PAN_REDACTED]", "CARD_PAN")
        _replace(_CPF_RE, "[CPF_REDACTED]", "CPF")
        _replace(_EMAIL_RE, "[EMAIL_REDACTED]", "EMAIL")
        _replace(_PHONE_RE, "[PHONE_REDACTED]", "PHONE")

        return RedactionResult(
            sanitized_text=current,
            redacted_types=redacted_types,
            redaction_count=count,
        )

    def contains_raw_pii(self, text: str) -> list[str]:
        """Return list of raw PII categories found in text (used by output_guard)."""
        return self.redact(text).redacted_types
