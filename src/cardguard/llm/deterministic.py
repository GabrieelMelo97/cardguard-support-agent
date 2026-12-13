"""Deterministic zero-cost LLM provider for local demo, CI, and reproducible evals.

Behaves like a real tool-calling model: emits structured ToolCallRequests on step 1,
reads tool outputs on step 2+, and synthesizes grounded Portuguese customer responses.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from cardguard.llm.base import LLMMessage, LLMResponse, TokenUsage, ToolCallRequest

_TX_RE = re.compile(r"\b(TX-\d{4})\b", re.IGNORECASE)
_AMOUNT_RE = re.compile(r"(?:r\$\s*)?(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})(?:,\d{2})?", re.IGNORECASE)


class DeterministicProvider:
    """Offline, zero-cost, 100% reproducible tool-calling provider."""

    provider_name = "deterministic"
    model_id = "deterministic-v1"

    def generate(
        self,
        messages: list[LLMMessage],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        user_messages = [m.content for m in messages if m.role == "user"]
        latest_user = user_messages[-1] if user_messages else ""
        lower_user = latest_user.lower()

        tool_outputs: list[tuple[str, dict[str, Any]]] = []
        for m in messages:
            if m.role == "tool" and m.tool_name:
                try:
                    parsed = json.loads(m.content)
                except json.JSONDecodeError:
                    parsed = {"raw": m.content}
                tool_outputs.append((m.tool_name, parsed))

        called_tools = [name for name, _ in tool_outputs]
        est_in = sum(len(m.content) // 4 for m in messages) + 280
        cached = 240 if len(messages) > 2 else 0

        # --- If tools have already executed, synthesize or chain next tool ---
        if tool_outputs:
            last_tool, last_data = tool_outputs[-1]

            # If user wanted to open a dispute and we just searched transactions, check/open
            if last_tool == "billing_search_transactions" and any(
                k in lower_user for k in ("contest", "chargeback", "estorn", "não reconhec")
            ):
                txs = last_data.get("transactions", [])
                if txs:
                    target_tx = txs[0]["tx_id"]
                    if "dispute_open_chargeback" not in called_tools and any(
                        k in lower_user for k in ("abrir", "contestar", "chargeback", "estornar")
                    ):
                        return self._tool_response(
                            "dispute_open_chargeback",
                            {"tx_id": target_tx, "reason": "UNRECOGNIZED_CHARGE"},
                            est_in,
                            cached,
                        )
                    if "dispute_check_eligibility" not in called_tools:
                        return self._tool_response(
                            "dispute_check_eligibility",
                            {"tx_id": target_tx},
                            est_in,
                            cached,
                        )

            answer = self._synthesize_from_tools(tool_outputs)
            return LLMResponse(
                content=answer,
                usage=TokenUsage(
                    input_tokens=est_in,
                    output_tokens=max(40, len(answer) // 4),
                    cached_tokens=cached,
                ),
                model_id=self.model_id,
                provider=self.provider_name,
            )

        # --- Step 1: Decide which ACI tool to invoke based on intent ---
        tx_match = _TX_RE.search(latest_user)
        tx_id = tx_match.group(1).upper() if tx_match else None

        # 1. Open chargeback / dispute (HIGH risk -> triggers native LangGraph HITL)
        if any(
            k in lower_user
            for k in ("abrir contestação", "contestar", "chargeback", "estornar compra")
        ):
            if tx_id:
                reason = "DUPLICATE_CHARGE" if "duplicad" in lower_user else "UNRECOGNIZED_CHARGE"
                return self._tool_response(
                    "dispute_open_chargeback",
                    {"tx_id": tx_id, "reason": reason},
                    est_in,
                    cached,
                )
            return self._tool_response(
                "billing_search_transactions",
                {"only_suspicious": True, "limit": 5},
                est_in,
                cached,
            )

        # 2. Check dispute eligibility (LOW risk)
        if any(k in lower_user for k in ("elegível", "posso contestar", "prazo")) and tx_id:
            return self._tool_response(
                "dispute_check_eligibility",
                {"tx_id": tx_id},
                est_in,
                cached,
            )

        # 3. Credit limit increase (HIGH risk -> triggers native LangGraph HITL if eligible)
        if any(
            k in lower_user
            for k in ("aumentar limite", "aumento de limite", "subir meu limite", "novo limite")
        ):
            requested = self._extract_amount(latest_user) or 20000.0
            return self._tool_response(
                "card_request_limit_increase",
                {"requested_limit_brl": requested},
                est_in,
                cached,
            )

        # 4. Temporary lock / unlock (MEDIUM risk)
        if any(k in lower_user for k in ("desbloquear", "destravar")):
            return self._tool_response(
                "card_toggle_temporary_lock",
                {"lock": False, "reason": "Solicitação de desbloqueio pelo titular"},
                est_in,
                cached,
            )
        if any(k in lower_user for k in ("bloquear", "perdi o cartão", "travar cartão")):
            return self._tool_response(
                "card_toggle_temporary_lock",
                {"lock": True, "reason": "Bloqueio preventivo solicitado pelo titular"},
                est_in,
                cached,
            )

        # 5. Invoice lookup (LOW risk)
        if any(k in lower_user for k in ("fatura", "boleto", "vencimento", "pagamento mínimo")):
            month_match = re.search(r"\b(20\d{2}-\d{2})\b", latest_user)
            args: dict[str, Any] = {}
            if month_match:
                args["reference_month"] = month_match.group(1)
            return self._tool_response("billing_get_invoice", args, est_in, cached)

        # 6. Transaction search / fraud check (LOW risk)
        if any(
            k in lower_user
            for k in ("transaç", "compra", "suspeit", "fraude", "extrato", "lançamento")
        ):
            only_susp = any(k in lower_user for k in ("suspeit", "fraude", "não reconhec"))
            return self._tool_response(
                "billing_search_transactions",
                {"only_suspicious": only_susp, "limit": 5},
                est_in,
                cached,
            )

        # 7. Default card summary (LOW risk)
        return self._tool_response("card_get_summary", {}, est_in, cached)

    def _tool_response(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        est_in: int,
        cached: int,
    ) -> LLMResponse:
        return LLMResponse(
            content="",
            tool_calls=[
                ToolCallRequest(
                    call_id=f"call_{uuid.uuid4().hex[:8]}",
                    name=tool_name,
                    arguments=arguments,
                )
            ],
            usage=TokenUsage(input_tokens=est_in, output_tokens=32, cached_tokens=cached),
            model_id=self.model_id,
            provider=self.provider_name,
        )

    @staticmethod
    def _extract_amount(text: str) -> float | None:
        m = _AMOUNT_RE.search(text)
        if not m:
            return None
        raw = m.group(1).replace(".", "").replace(" ", "")
        try:
            return float(raw)
        except ValueError:
            return None

    @staticmethod
    def _synthesize_from_tools(tool_outputs: list[tuple[str, dict[str, Any]]]) -> str:
        name, data = tool_outputs[-1]

        if data.get("hitl_rejected"):
            note = data.get("reviewer_note") or "Aprovação negada pelo revisor."
            return (
                f"A solicitação ({name}) não foi efetivada após revisão humana (HITL). "
                f"Motivo registrado: {note}"
            )

        if not data.get("ok", True):
            explanation = (
                data.get("explanation") or data.get("error") or "Não elegível pela política."
            )
            return f"Não foi possível concluir a operação: {explanation}"

        if name == "card_get_summary":
            return (
                f"Resumo do seu cartão {data['brand']} final **{data['card_last4']}** "
                f"(Segmento {data['segment']}):\n"
                f"- **Status:** {data['status']}\n"
                f"- **Limite Total:** R$ {data['credit_limit_brl']:,.2f}\n"
                f"- **Limite Disponível:** R$ {data['available_limit_brl']:,.2f}\n"
                f"- **Dia de Vencimento:** todo dia {data['due_day']}"
            )

        if name == "card_toggle_temporary_lock":
            verb = (
                "bloqueado temporariamente" if data["action"] == "TEMP_LOCKED" else "desbloqueado"
            )
            return (
                f"Pronto! Seu cartão final **{data['card_last4']}** foi **{verb}** com sucesso "
                f"(status atual: `{data['status']}`). A operação foi registrada na trilha de auditoria."
            )

        if name == "billing_get_invoice":
            return (
                f"Detalhes da sua fatura **{data['reference_month']}** (`{data['invoice_id']}`):\n"
                f"- **Status:** {data['status']}\n"
                f"- **Valor Total:** R$ {data['total_amount_brl']:,.2f}\n"
                f"- **Pagamento Mínimo:** R$ {data['minimum_payment_brl']:,.2f}\n"
                f"- **Vencimento:** {data['due_date']}\n"
                f"- **Linha Digitável (mascarada):** `{data['barcode_masked']}`"
            )

        if name == "billing_search_transactions":
            txs = data.get("transactions", [])
            if not txs:
                return "Não encontrei transações correspondentes aos filtros informados."
            lines = ["Encontrei as seguintes transações recentes no seu cartão:"]
            for t in txs:
                flag = " ⚠️ [Alerta Antifraude]" if t["fraud_flag_score"] >= 0.5 else ""
                lines.append(
                    f"- **{t['tx_id']}** | {t['date']} | {t['merchant']} | "
                    f"R$ {t['amount_brl']:,.2f} ({t['status']}){flag}"
                )
            lines.append(
                "Se não reconhecer alguma compra, informe o código (ex.: `TX-9001`) para avaliarmos a contestação."
            )
            return "\n".join(lines)

        if name == "dispute_check_eligibility":
            return data.get("explanation", "Análise de elegibilidade concluída.")

        if name == "dispute_open_chargeback":
            return (
                f"Contestação aberta com sucesso após aprovação humana (HITL)!\n"
                f"- **Protocolo:** `{data['dispute_id']}`\n"
                f"- **Transação:** `{data['tx_id']}` (R$ {data['amount_brl']:,.2f})\n"
                f"- **Crédito Provisório:** R$ {data['provisional_credit_brl']:,.2f}\n"
                f"- **Status:** `{data['status']}`"
            )

        if name == "card_request_limit_increase":
            return (
                f"Aumento de limite efetivado após aprovação humana (HITL)!\n"
                f"- **Protocolo:** `{data['request_id']}`\n"
                f"- **Limite Anterior:** R$ {data['previous_limit_brl']:,.2f}\n"
                f"- **Novo Limite Aprovado:** R$ {data['approved_limit_brl']:,.2f}"
            )

        return f"Operação '{name}' concluída com sucesso."
