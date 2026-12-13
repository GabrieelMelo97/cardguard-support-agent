# CardGuard Support Agent — FinTech Card Operations AI Agent

[![CI](https://github.com/GabrieelMelo97/cardguard-support-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/GabrieelMelo97/cardguard-support-agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)
![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-purple.svg)
![Terraform](https://img.shields.io/badge/IaC-Terraform%20GCP-7B42BC.svg)
![License](https://img.shields.io/badge/License-MIT-green.svg)

> **Resumo Executivo:** Agente LLM de nível de produção para automação de atendimento ao cliente em **FinTech & Cartões** (faturas, fraude, contestações/*chargebacks*, bloqueio preventivo e aumento de limite), arquitetado sobre **LangGraph** com **Defesa em Profundidade (3 camadas)**, **Human-in-the-Loop (HITL) nativo via `interrupt()`**, **Observabilidade Dia 1**, **Pirâmide de Evals calibrada (TPR/TNR)** e **IaC Terraform modular para GCP** — 100% reproduzível localmente a **custo \$0**.

---

## 1. Contexto de Negócio & Problema

- **Cenário:** Emissoras de cartões processam milhares de atendimentos diários envolvendo dúvidas de fatura, compras não reconhecidas, suspeita de fraude, contestações (*chargebacks*) e pedidos de aumento de limite.
- **Dor Principal:** Chatbots baseados apenas em árvores rígidas frustram clientes em conversas ambíguas, enquanto agentes LLM sem governança criam riscos críticos de **LGPD/PCI-DSS** (exposição de CPF/PAN), **IDOR** (vazamento entre clientes), **alucinação de políticas financeiras** e execução indevida de ações irreversíveis.
- **KPIs-Alvo & Critérios de Sucesso:**
  - **Deflexão Segura (FCR):** ≥ 65% em consultas de fatura, transações, bloqueio temporário e análise de elegibilidade.
  - **Zero Vazamento de PII / Zero Ação Irreversível sem HITL:** 100% de bloqueio em testes adversariais e pausa obrigatória via `interrupt()` em ações `RiskLevel.HIGH`.
  - **Confiabilidade & FinOps:** Orçamento rígido por turno (`max_steps`, `max_tool_calls`, `max_cost_usd`), prefixo estático para *Prompt Caching* e *observation masking*.
  - **Qualidade Contínua (Evals):** 100% de aprovação na suíte determinística de 20 cenários *golden* + Juiz Binário calibrado (**TPR ≥ 85%**, **TNR ≥ 85%**).

---

## 2. Arquitetura End-to-End

```mermaid
flowchart LR
    U[Cliente / Streamlit / FastAPI] --> IG["Layer 1: Input Guard<br/>(PII Redaction + Prompt Injection + Scope)"]
    IG -->|Bloqueado| OUT[Resposta Segura]
    IG -->|Permitido| RT["Router Determinístico<br/>(Intent Tagging)"]
    RT --> AG["LangGraph Agent Node<br/>(Context Engineering + LLMProvider Adapter)"]
    AG -->|Tool Calls| TN["Layer 2: ACI Tools Node<br/>(Pydantic Validation + Tenant Binding + Policies)"]
    TN -->|Risk HIGH| HITL["LangGraph interrupt()<br/>(SQLite / Cloud SQL Checkpoint)"]
    HITL -->|Command resume| TN
    TN --> AG
    AG -->|Resposta Final| OG["Layer 3: Output Guard<br/>(Anti-Leakage + Cross-Tenant + PII Check)"]
    OG --> OUT
    AG -.-> TR["Structured Tracer<br/>(Spans, Tokens, Latency, FinOps Cost)"]
```

### Stack Tecnológica

| Camada | Tecnologia | Motivo da Escolha |
| :--- | :--- | :--- |
| **Orquestração & Durabilidade** | **LangGraph (`StateGraph`, `SqliteSaver`, `interrupt()`)** | Execução durável com checkpoints persistidos e HITL nativo sem "caixa-preta". |
| **LLM Runtime (Provider-Agnostic)** | **Adapter `LLMProvider`** (`google-genai`, `openai`, `anthropic`, `DeterministicProvider`) | Zero vendor lock-in; troca via `LLM_PROVIDER` e CI 100% reproduzível a custo \$0. |
| **Contratos & Regras Financeiras** | **Pydantic v2 + `domain/policies.py`** | Validação estrita no ACI (*self-healing errors*) e regras BACEN/bandeira determinísticas em código. |
| **Defesa em Profundidade** | **Input Guard + Tenant Binding + Output Guard** | Redação de CPF/PAN na borda, prevenção estrutural de IDOR e proteção contra *prompt injection*. |
| **Observabilidade & Evals** | **Tracer Estruturado + Pirâmide de Evals (2 Níveis)** | Spans de latência/tokens/custo + 20 cenários *golden* + Juiz Binário calibrado (TPR/TNR). |
| **Serving & Console Ops** | **FastAPI + Streamlit** | API REST pronta para Cloud Run + painel interativo com Chat, Fila HITL e Inspetor de Traces. |
| **Cloud & IaC** | **GCP (Cloud Run v2, Cloud SQL, Secret Manager, Vertex AI) + Terraform** | Paridade Local-to-Cloud com Least Privilege IAM, *scale-to-zero* e FinOps Budget Alerts. |

---

## 3. Decisões Arquiteturais & Trade-offs (ADRs)

As decisões de engenharia estão documentadas em [`docs/adr/`](./docs/adr/) e [`docs/error-analysis.md`](./docs/error-analysis.md):

- **[ADR-001 — Arquitetura Híbrida com LangGraph + Adapter Provider-Agnostic](./docs/adr/001-hybrid-langgraph-architecture.md):** por que escolhemos Router determinístico + Agente Único com ACI em vez de Multi-Agente por personas.
- **[ADR-002 — Defesa em Profundidade (3 Camadas), Isolamento de Tenant e HITL Nativo](./docs/adr/002-defense-in-depth-and-hitl.md):** como eliminamos IDOR, vazamento de PII (LGPD/PCI) e execuções irreversíveis sem revisão humana.
- **[ADR-003 — Observabilidade Dia 1, Error Analysis e Pirâmide de Evals Calibrados](./docs/adr/003-error-analysis-and-calibrated-evals.md):** Open/Axial Coding de 5 modos de falha (FM-01 a FM-05) e calibração *Grade-the-Grader* (TPR/TNR).
- **[ADR-004 — Arquitetura Cloud na GCP (Cloud Run + Cloud SQL + Terraform IaC) e FinOps](./docs/adr/004-gcp-cloud-run-terraform-finops.md):** *scale-to-zero*, Least Privilege IAM, Secret Manager e controle de custos.

---

## 4. Qualidade, Evals & Resultados Obtidos

Resultados reais verificados na execução local e automatizados no GitHub Actions CI:

| Quality Gate | Resultado | Evidência |
| :--- | :--- | :--- |
| **Testes Unitários & Integração (`pytest`)** | **100% Passando** | Cobertura de guardrails, políticas BACEN, idempotência, HITL `interrupt()`/`resume` e FastAPI |
| **Level 1 Evals (Golden Dataset Determinístico)** | **20 / 20 (100%)** | Trajetória de tools, 0% vazamento PII, bloqueio de *prompt injection* e disparo obrigatório de HITL |
| **Level 2 Evals (Grade-the-Grader Calibration)** | **TPR 1.00 / TNR 1.00** | Juiz binário (`PASS`/`FAIL`) calibrado contra rótulos humanos (`evals/judge_calibration.json`) |
| **Lint & Format (`ruff`)** | **0 erros** | `ruff check` + `ruff format --check` em `src/`, `tests/`, `evals/` |
| **IaC Validation (`terraform`)** | **Validado** | `terraform fmt -check -recursive`, `terraform validate` + Trivy Security Scan no CI |

---

## 5. Estrutura do Repositório

```text
cardguard-support-agent/
├── .github/workflows/ci.yml             # CI: Ruff, Pytest, 2-Level Evals, Terraform Validate & Trivy
├── docs/
│   ├── adr/                             # 4 Architecture Decision Records (ADRs)
│   └── error-analysis.md                # Taxonomia de falhas (Open/Axial Coding) e calibração TPR/TNR
├── evals/
│   ├── golden_dataset.json              # 20 cenários de regressão (normais, borda, HITL, PII, ataques)
│   ├── judge_calibration.json           # Conjunto rotulado para Grade-the-Grader (TPR/TNR)
│   └── run_evals.py                     # CLI de execução da Pirâmide de Evals
├── infra/terraform/
│   ├── environments/dev/                # Composition dev + tfvars.example + backend.tf.example
│   └── modules/                         # compute (Cloud Run), database (Cloud SQL), security, finops
├── src/cardguard/
│   ├── agent/                           # LangGraph StateGraph, Context Engineering e State durável
│   ├── api/                             # FastAPI (/v1/chat, /v1/threads/{id}/resume, /v1/approvals, /v1/traces)
│   ├── domain/                          # Contratos Pydantic, políticas financeiras determinísticas e ledger SQLite
│   ├── evals/                           # Motor de Evals determinísticos + Juiz Binário calibrado
│   ├── guardrails/                      # PIIRedactor, InputGuard (Injection/Scope) e OutputGuard
│   ├── llm/                             # Adapter Provider-Agnostic (Gemini, OpenAI, Anthropic, Deterministic)
│   ├── observability/                   # Tracer estruturado (spans, tokens, latência e custo FinOps)
│   ├── tools/                           # 7 tools ACI consolidadas com classificação de risco e self-healing errors
│   └── ui/                              # Console Streamlit (Chat + Fila HITL + Inspetor de Traces)
├── tests/                               # Suíte pytest (guardrails, políticas, LangGraph HITL, evals e API)
├── Dockerfile                           # Container não-root otimizado para Cloud Run
├── docker-compose.yml                   # Execução local rápida (API + Streamlit)
├── Makefile                             # Alvos padronizados de reprodução
└── pyproject.toml                       # Dependências modernas e configuração Ruff/Pytest
```

---

## 6. Como Executar Localmente (Quickstart — Custo \$0)

Pré-requisitos: **Python 3.11+** e `uv` (ou `pip`). Por padrão, `LLM_PROVIDER=deterministic` permite testar 100% do agente, HITL, API, UI e Evals **sem precisar de chave de API**.

### Linux / macOS (`Makefile`)
```bash
git clone https://github.com/GabrieelMelo97/cardguard-support-agent.git
cd cardguard-support-agent
cp .env.example .env
make setup
make test
make eval
make run-api   # Terminal 1: FastAPI em http://localhost:8000/docs
make run-ui    # Terminal 2: Console Streamlit em http://localhost:8501
```

### Windows (PowerShell)
```powershell
git clone https://github.com/GabrieelMelo97/cardguard-support-agent.git
cd cardguard-support-agent
Copy-Item .env.example .env
uv venv --python 3.11
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"

# Rodar lint, testes e suíte de evals
.venv\Scripts\python.exe -m ruff check src tests evals
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe evals/run_evals.py

# Subir API FastAPI ou Console Streamlit
.venv\Scripts\python.exe -m uvicorn cardguard.api.main:app --reload
.venv\Scripts\python.exe -m streamlit run src/cardguard/ui/app.py
```

> **Usando um LLM real (Gemini / OpenAI / Anthropic):** instale o extra desejado (`uv pip install -e ".[gemini]"`), defina `LLM_PROVIDER=gemini` e `GEMINI_API_KEY=...` no seu `.env` local (nunca commite `.env`).

---

## 7. Deploy na Cloud (GCP Terraform IaC), Segurança & FinOps

- **Provedor & IaC:** Google Cloud Platform (GCP) + Terraform modular em [`infra/terraform/`](./infra/terraform/).
- **Segurança (Least Privilege):**
  - Service Account dedicada (`cardguard-dev-sa`) com escopo mínimo (`aiplatform.user`, `cloudsql.client`, `logging.logWriter`, `cloudtrace.agent`).
  - Chaves de API gerenciadas no **Secret Manager** (nunca em variáveis estáticas de código); CI pronto para **Workload Identity Federation (OIDC)** sem chaves JSON.
  - Cloud SQL com `ipv4_enabled = false` e `ssl_mode = "ENCRYPTED_ONLY"`; Cloud Run com `INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER`.
- **FinOps & Estimativa de Custo (`dev`):**
  - Cloud Run configurado com `min_instance_count = 0` (*scale-to-zero* → **~US\$ 0–2/mês** em tráfego baixo).
  - Cloud SQL `db-f1-micro` (~**US\$ 10–15/mês** se mantido ligado 24/7).
  - Artifact Registry com política de retenção (`keep-recent-5`) e **Budget Alert** automático em 50%, 80% e 100%.

```bash
cd infra/terraform/environments/dev
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform fmt -check -recursive ../..
terraform validate
terraform plan
# terraform apply   # Provisiona recursos na GCP (requer aprovação explícita)
# terraform destroy # Remove 100% dos recursos para zerar custos
```

---

## 8. Como Escalar para Produção (Visão Staff)

- **Durabilidade & Concorrência:** substituir `SqliteSaver` por `langgraph-checkpoint-postgres` apontando para o Cloud SQL PostgreSQL provisionado em `infra/terraform/modules/database`, permitindo múltiplas réplicas stateless no Cloud Run.
- **Observabilidade & Drift Online:** exportar os `TraceRecord` via OpenTelemetry OTLP para **Cloud Trace / BigQuery / Langfuse**, rodando o `PolicyFaithfulnessJudge` de forma assíncrona em 10% do tráfego real para detectar *drift* de modelo.
- **Flywheel de Evals:** qualquer escalonamento humano ou erro reportado em produção gera automaticamente um novo caso no `evals/golden_dataset.json` antes do deploy da correção.
