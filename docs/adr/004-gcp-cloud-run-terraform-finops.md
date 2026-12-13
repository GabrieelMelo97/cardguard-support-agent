# ADR-004: Arquitetura Cloud na GCP (Cloud Run + Cloud SQL + Terraform IaC) e FinOps

- **Status:** Aceito
- **Data:** 2026-12-13

## Contexto
Um projeto de portfólio de nível Staff deve permitir que qualquer recrutador ou entrevistador execute 100% da aplicação localmente a custo \$0, mas também comprovar domínio real de infraestrutura em nuvem, segurança IAM (*Least Privilege*), gerenciamento de segredos e governança de custos (FinOps).

## Decisão
Estruturamos **Paridade Local-to-Cloud** na **Google Cloud Platform (GCP)** com **Terraform modular** em `infra/terraform/`:
- **Compute (`modules/compute`):** **Cloud Run v2** com *scale-to-zero* (`min_instance_count = 0`), concurrency controlada e imagem armazenada no **Artifact Registry** (com política de limpeza de versões antigas).
- **Persistência Durável (`modules/database`):** **Cloud SQL for PostgreSQL** (substituindo o SQLite local para checkpoints do LangGraph, aprovações HITL e traces em produção), com backups automatizados e criptografia em repouso.
- **Segurança (`modules/security`):** Service Account dedicada com **Least Privilege** (`roles/aiplatform.user`, `roles/cloudsql.client`, `roles/secretmanager.secretAccessor`, `roles/logging.logWriter`), chaves de API armazenadas no **Secret Manager** e documentação de **Workload Identity Federation (OIDC)** para deploy via GitHub Actions sem chaves JSON estáticas.
- **FinOps (`modules/finops`):** labels obrigatórias (`project`, `env`, `managed_by`, `domain`, `cost_center`) em 100% dos recursos + **Budget Alert** configurável com limiares em 50%, 80% e 100% do orçamento mensal.
- **CI Gate de Infraestrutura:** `terraform fmt -check -recursive`, `terraform init -backend=false`, `terraform validate` e scan estático de segurança (`trivy config infra/`) automatizados no GitHub Actions.

## Alternativas Consideradas
1. **GKE (Kubernetes):** Rejeitado para esta escala — custo fixo de control plane/nós e sobrecarga operacional desnecessária para uma API HTTP stateless com checkpoints em banco gerenciado.
2. **Cloud Functions:** Rejeitado — menor flexibilidade para containers FastAPI completos, controle fino de concorrência e streaming futuro (SSE/WebSockets).

## Consequências & Trade-offs
- **Positivas:** Custo próximo de zero em ociosidade no compute (Cloud Run *scale-to-zero*), governança FinOps nativa e validação contínua de segurança IaC no CI.
- **Negativas / Riscos:** Cloud SQL possui custo mínimo contínuo enquanto ligado (estimativa `~US$ 12–18/mês` em `db-f1-micro` dev). Documentamos explicitamente `terraform destroy` e mantemos o modo local 100% SQLite a custo \$0.
