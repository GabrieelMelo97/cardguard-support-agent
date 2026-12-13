# ADR-003: Observabilidade Dia 1, Error Analysis e Pirâmide de Evals Calibrados

- **Status:** Aceito
- **Data:** 2026-12-13

## Contexto
Agentes LLM degradam silenciosamente após pequenos ajustes de prompt, troca de modelo ou mudança em retorno de tools. Avaliar qualidade apenas com "vibe-checking" manual ou notas genéricas Likert de 1 a 5 (ex.: "nota de utilidade") não detecta regressões críticas em produção.

## Decisão
Adotamos o ciclo de **Observabilidade + Error Analysis + Pirâmide de Evals** (Hamel Husain, Shreya Shankar e Eugene Yan):
1. **Tracing Estruturado (Dia 1):** cada execução grava um `TraceRecord` com `trace_id`, `thread_id`, `prompt_version`, `model_id`, lista de `SpanRecord` (guardrails, router, LLM, tools, HITL), latência (ms), tokens de entrada/saída, estimativa de *prompt cache hit* e custo em USD, persistidos em SQLite (paridade para Cloud Trace / BigQuery na GCP).
2. **Error Analysis Documentado (`docs/error-analysis.md`):** taxonomia explícita de 5 modos de falha reais derivados de *Open Coding → Axial Coding* no domínio de cartões.
3. **Pirâmide de Evals Automatizada no CI:**
   - **Nível 1 (Determinístico — 100% em CI):** 20 cenários *golden* (`evals/golden_dataset.json`) validando trajetória de tools, ausência de vazamento de PII, disparo obrigatório de HITL em ações de alto risco, bloqueio de *prompt injection*, teto de passos e latência.
   - **Nível 2 (LLM-as-a-Judge Binário `PASS`/`FAIL` + Grade-the-Grader):** juiz focado em um único critério por vez (*Policy & Grounding Faithfulness*) com justificativa antes do veredito e calibração explícita contra rótulos humanos medindo **TPR (Sensibilidade)** e **TNR (Especificidade)** (`evals/judge_calibration.json`).

## Alternativas Consideradas
1. **Escalas Likert 1–5 com um único juiz genérico:** Rejeitado — baixa concordância com humanos em valores intermediários (3 vs 4) e impossibilidade de isolar qual falha raiz regrediu.
2. **Dependência obrigatória de SaaS externo (LangSmith/Arize) para rodar localmente:** Rejeitado — quebra o requisito de reprodutibilidade *Local-First* a custo \$0. O tracer interno segue formato compatível com OpenTelemetry para exportação direta a Langfuse/Cloud Trace em produção.

## Consequências & Trade-offs
- **Positivas:** Regressões de segurança, trajetória ou política quebram o build no GitHub Actions antes do merge; cada bug futuro vira um novo caso permanente no `golden_dataset.json`.
- **Negativas / Riscos:** A manutenção do dataset *golden* exige disciplina da equipe a cada nova regra de negócio.
