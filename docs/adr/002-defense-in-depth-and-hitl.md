# ADR-002: Defesa em Profundidade (3 Camadas), Isolamento de Tenant e HITL Nativo

- **Status:** Aceito
- **Data:** 2026-12-13

## Contexto
No domínio de cartões e meios de pagamento (regulado por LGPD, PCI-DSS e normas do BACEN), confiar apenas no *system prompt* para impedir vazamento de dados pessoais (CPF, PAN do cartão), *prompt injection* ou execução indevida de ações irreversíveis (bloqueio definitivo, estorno, abertura de *chargeback*) é inaceitável em produção.

## Decisão
Implementamos **Defesa em Profundidade em 3 Camadas determinísticas fora do LLM**:
1. **Camada 1 — Input Guardrails (`input_guard`):**
   - **Pseudonimização/Redação de PII na borda (`PIIRedactor`):** detecta e mascara CPF, números de cartão (13–19 dígitos), e-mails e telefones antes que o texto chegue ao provedor de LLM.
   - **Detecção de Prompt Injection & Escopo:** bloqueia tentativas de *jailbreak*, sobrescrita de instruções ou exfiltração de prompt antes de acionar o loop do agente.
2. **Camada 2 — Tool & Execution Guardrails (`aci.py` + `tools_node`):**
   - **Tenant Binding Confiável:** `customer_id` é injetado exclusivamente pelo contexto autenticado do servidor (`AgentState.customer_id`), **nunca** como parâmetro livre escolhido pelo LLM — eliminando risco de acesso *cross-tenant* (IDOR).
   - **Classificação de Risco & HITL Nativo (`langgraph.types.interrupt`):**
     - `LOW` (leitura): execução automática (`card_get_summary`, `billing_get_invoice`, `billing_search_transactions`, `dispute_check_eligibility`).
     - `MEDIUM` (reversível): execução com trilha de auditoria (`card_toggle_temporary_lock`).
     - `HIGH` (irreversível/financeiro): pausa obrigatória via `interrupt()` apresentando o payload exato e `idempotency_key` para aprovação explícita de um analista/cliente (`dispute_open_chargeback`, `card_request_limit_increase`).
   - **Regras Financeiras em Código Determinístico (`domain/policies.py`):** prazos de contestação (até 90 dias), elegibilidade de crédito provisório e teto de aumento de limite são calculados em Python puro, nunca pelo LLM.
3. **Camada 3 — Output Guardrails (`output_guard`):**
   - Bloqueia vazamento de trechos do *system prompt*, padrões brutos de CPF/PAN não mascarados e identificadores de outros clientes.

## Alternativas Consideradas
1. **Guardrails exclusivamente via System Prompt:** Rejeitado — vulnerável a *prompt injection* e variações probabilísticas entre versões de modelo.
2. **LLM-as-a-Guardrail síncrono em todas as mensagens:** Rejeitado para a camada base por adicionar 400–800ms de latência e custo por turno; reservado apenas como camada complementar futura para casos ambíguos.

## Consequências & Trade-offs
- **Positivas:** Conformidade demonstrável com LGPD/PCI-DSS, prevenção estrutural de IDOR, idempotência em ações de escrita e auditoria completa de aprovações humanas.
- **Negativas / Riscos:** Regras baseadas em regex/heurísticas na camada de *prompt injection* podem ter falsos negativos em ataques muito sofisticados. Mitigado combinando com permissões mínimas (Least Privilege), tenant binding no servidor e HITL em toda ação de alto risco.
