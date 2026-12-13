variable "project_id" {
  type        = string
  description = "GCP Project ID."
}

variable "region" {
  type        = string
  default     = "us-central1"
  description = "GCP Region."
}

variable "project_name" {
  type        = string
  default     = "cardguard"
  description = "Short slug used for resource naming."
}

variable "environment" {
  type        = string
  default     = "dev"
  description = "Environment name."
}

variable "image_uri" {
  type        = string
  description = "Artifact Registry container image URI for the CardGuard API."
}

variable "db_tier" {
  type        = string
  default     = "db-f1-micro"
  description = "Cloud SQL machine tier (FinOps minimal tier for dev)."
}

variable "billing_account" {
  type        = string
  default     = ""
  description = "Optional GCP Billing Account ID for budget alerts."
}

variable "project_number" {
  type        = string
  default     = ""
  description = "Optional GCP Project Number for budget scope."
}

variable "monthly_budget_usd" {
  type        = number
  default     = 25
  description = "Monthly FinOps budget cap in USD."
}
