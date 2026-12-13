# ADR-001: Arquitetura Híbrida com LangGraph + Adapter Provider-Agnostic

- **Status:** Aceito
- **Data:** 2026-12-13

## Contexto
Sistemas de atendimento ao cliente em FinTech & Cartões precisam combinar previsibilidade regulatória (triagem, guardrails, pausas de aprovação humana) com flexibilidade conversacional (dúvidas de fatura, suspeita de fraude, contestação de transações e ajuste de limite). Construir um agente puramente autônomo sem controle de fluxo gera latência imprevisível, alto custo de tokens e risco de violação de políticas; por outro lado, um chatbot baseado apenas em árvores rígidas falha em conversas multi-turno com ambiguidade.

## Decisão
Adotamos uma **arquitetura híbrida sobre LangGraph (`StateGraph`)** combinada com uma **interface `LLMProvider` provider-agnostic**:
1. **Fluxo Determinístico nas Bordas:** nós dedicados de `input_guard` (PII + Prompt Injection + Escopo), `router` (classificação de intenção/atalhos seguros) e `output_guard` (verificação determinística de vazamento e conformidade).
2. **Agente Único com ACI no Núcleo:** um único agente bem equipado com 7 tools consolidadas e namespaced (`card_*`, `billing_*`, `dispute_*`) em vez de múltiplos agentes por "personas" (evitando telefone sem fio e custo multiplicado).
3. **Execução Durável via LangGraph Checkpointer:** `SqliteSaver` localmente e `PostgresSaver` (Cloud SQL) na GCP, habilitando **`interrupt()` / `Command(resume=...)` nativo** para pausar e retomar ações de alto risco com Human-in-the-Loop (HITL).
4. **Adapter Provider-Agnostic:** suporte a `google-genai` (Gemini / Vertex AI), `openai`, `anthropic` e `DeterministicProvider` (offline, custo \$0, 100% reproduzível em CI e para avaliadores sem API key).

## Alternativas Consideradas
1. **Multi-Agente por Personas (CrewAI / AutoGen):** Rejeitado — introduz complexidade de coordenação, maior taxa de erro composta e maior consumo de tokens sem necessidade real de isolamento de contexto neste escopo.
2. **LangChain Chains + AgentExecutor legado:** Rejeitado — abstração opaca que dificulta inspecionar payloads de mensagens, otimizar *Prompt Caching* e implementar checkpoints duráveis com HITL nativo.
3. **Acoplamento direto a um único SDK de LLM:** Rejeitado — gera vendor lock-in e impede rodar testes e evals de regressão em CI sem chaves de API pagas.

## Consequências & Trade-offs
- **Positivas:** Controle total do ciclo de vida do estado, suporte nativo a pausas HITL, observabilidade por nó, troca de provedor via variável de ambiente (`LLM_PROVIDER`) e CI determinístico a custo \$0.
- **Negativas / Riscos:** Exige manter uma camada fina de tradução de *tool calls* no adapter para cada provedor de LLM. Mitigado por testes de contrato unitários sobre o formato normalizado `LLMResponse`.
