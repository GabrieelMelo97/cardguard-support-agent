variable "project_id" {
  type        = string
  description = "GCP project ID."
}

variable "project_name" {
  type        = string
  description = "Short project slug."
}

variable "environment" {
  type        = string
  description = "Deployment environment (dev, prod)."
}

variable "labels" {
  type        = map(string)
  description = "Mandatory FinOps labels."
}

resource "google_service_account" "agent_runtime" {
  project      = var.project_id
  account_id   = "${var.project_name}-${var.environment}-sa"
  display_name = "CardGuard Agent Runtime SA (${var.environment})"
  description  = "Least-privilege runtime identity for CardGuard Cloud Run service."
}

locals {
  runtime_roles = toset([
    "roles/aiplatform.user",
    "roles/cloudsql.client",
    "roles/logging.logWriter",
    "roles/cloudtrace.agent",
  ])
}

resource "google_project_iam_member" "runtime_roles" {
  for_each = local.runtime_roles
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.agent_runtime.email}"
}

resource "google_secret_manager_secret" "llm_api_key" {
  project   = var.project_id
  secret_id = "${var.project_name}-${var.environment}-llm-api-key"
  labels    = var.labels

  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_iam_member" "runtime_secret_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.llm_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}

output "service_account_email" {
  value       = google_service_account.agent_runtime.email
  description = "Least-privilege Service Account email for Cloud Run."
}

output "llm_api_key_secret_id" {
  value       = google_secret_manager_secret.llm_api_key.secret_id
  description = "Secret Manager ID holding the LLM provider API key."
}
