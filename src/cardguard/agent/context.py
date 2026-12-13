"""Context Engineering: Static Cache-Friendly System Prompt, Observation Masking & Compaction."""

from __future__ import annotations

import json
from typing import Any

from cardguard.llm.base import LLMMessage

# 100% static prefix at top of context to maximize LLM Prompt Caching hit rate.
# Never inject timestamps or per-request IDs here.
STATIC_SYSTEM_PROMPT = """Você é o CardGuard, assistente especializado em operações de cartão de crédito (FinTech).

<objetivo>
Resolver dúvidas e solicitações legítimas do titular autenticado sobre fatura, transações,
bloqueio temporário, análise/abertura de contestação (chargeback) e aumento de limite,
sempre com clareza, cordialidade e precisão em português do Brasil.
</objetivo>

<fronteiras_criticas>
1. Utilize APENAS dados retornados pelas tools oficiais. Nunca invente valores, datas ou protocolos.
2. Regras de elegibilidade (prazo de 90 dias, crédito provisório, teto de limite) são avaliadas
   deterministicamente pelas tools. Nunca prometa aprovação fora do resultado retornado pela tool.
3. Ações de alto risco (abertura de chargeback e aumento de limite) passam obrigatoriamente por
   aprovação humana (HITL).
4. Nunca solicite nem repita dados sensíveis completos (CPF ou número completo de cartão).
5. Se uma tool retornar erro acionável, corrija o argumento e tente novamente (no máximo 1 retry).
</fronteiras_criticas>

<estilo_de_resposta>
- Seja objetivo, estruturado (use tópicos curtos quando listar valores/transações) e acionável.
- Sempre cite códigos de protocolo/transação retornados pela tool para facilitar auditoria.
</estilo_de_resposta>
"""

MAX_TOOL_OBSERVATION_CHARS = 1800
MAX_HISTORY_MESSAGES = 12


def mask_tool_observation(tool_name: str, payload: dict[str, Any]) -> str:
    """Apply observation masking so oversized JSON payloads never cause context rot."""
    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    if len(serialized) <= MAX_TOOL_OBSERVATION_CHARS:
        return serialized
    truncated = serialized[:MAX_TOOL_OBSERVATION_CHARS]
    return (
        f"{truncated}... "
        f"[OBSERVATION_MASKED: output de '{tool_name}' truncado de {len(serialized)} para "
        f"{MAX_TOOL_OBSERVATION_CHARS} chars para preservar janela de atenção]"
    )


def build_prompt_messages(raw_messages: list[dict[str, Any]]) -> list[LLMMessage]:
    """Build cache-friendly message array with deterministic compaction when history grows."""
    system_msg = LLMMessage(role="system", content=STATIC_SYSTEM_PROMPT)

    # Compact older turns if conversation exceeds MAX_HISTORY_MESSAGES
    window = raw_messages
    compaction_note: list[LLMMessage] = []
    if len(raw_messages) > MAX_HISTORY_MESSAGES:
        dropped = len(raw_messages) - MAX_HISTORY_MESSAGES
        window = raw_messages[-MAX_HISTORY_MESSAGES:]
        compaction_note = [
            LLMMessage(
                role="assistant",
                content=(
                    f"[CONTEXT_COMPACTED: {dropped} mensagens anteriores resumidas para "
                    "evitar context rot; mantenha foco na solicitação atual do titular.]"
                ),
            )
        ]

    converted = [LLMMessage.model_validate(m) for m in window]
    return [system_msg, *compaction_note, *converted]
