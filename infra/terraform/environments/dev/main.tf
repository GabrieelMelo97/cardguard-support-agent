terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  common_labels = {
    project     = var.project_name
    env         = var.environment
    managed_by  = "terraform"
    domain      = "fintech-cards"
    cost_center = "ai-customer-support"
  }
}

module "security" {
  source = "../../modules/security"

  project_id   = var.project_id
  project_name = var.project_name
  environment  = var.environment
  labels       = local.common_labels
}

module "database" {
  source = "../../modules/database"

  project_id   = var.project_id
  region       = var.region
  project_name = var.project_name
  environment  = var.environment
  tier         = var.db_tier
  labels       = local.common_labels
}

module "compute" {
  source = "../../modules/compute"

  project_id               = var.project_id
  region                   = var.region
  project_name             = var.project_name
  environment              = var.environment
  image_uri                = var.image_uri
  service_account_email    = module.security.service_account_email
  llm_api_key_secret_id    = module.security.llm_api_key_secret_id
  cloudsql_connection_name = module.database.instance_connection_name
  labels                   = local.common_labels
}

module "finops" {
  source = "../../modules/finops"

  billing_account    = var.billing_account
  project_number     = var.project_number
  project_name       = var.project_name
  environment        = var.environment
  monthly_budget_usd = var.monthly_budget_usd
}
