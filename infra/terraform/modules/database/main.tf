variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "project_name" {
  type = string
}

variable "environment" {
  type = string
}

variable "tier" {
  type    = string
  default = "db-f1-micro"
}

variable "labels" {
  type = map(string)
}

resource "google_sql_database_instance" "checkpoints" {
  project             = var.project_id
  name                = "${var.project_name}-${var.environment}-pg"
  region              = var.region
  database_version    = "POSTGRES_16"
  deletion_protection = var.environment == "prod"

  settings {
    tier              = var.tier
    availability_type = var.environment == "prod" ? "REGIONAL" : "ZONAL"
    disk_autoresize   = true
    disk_size         = 10
    user_labels       = var.labels

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = var.environment == "prod"
      start_time                     = "03:00"
    }

    ip_configuration {
      ipv4_enabled = false
      ssl_mode     = "ENCRYPTED_ONLY"
    }

    database_flags {
      name  = "log_checkpoints"
      value = "on"
    }

    database_flags {
      name  = "log_connections"
      value = "on"
    }
  }
}

resource "google_sql_database" "cardguard" {
  project  = var.project_id
  name     = "cardguard"
  instance = google_sql_database_instance.checkpoints.name
}

output "instance_connection_name" {
  value       = google_sql_database_instance.checkpoints.connection_name
  description = "Cloud SQL connection name for LangGraph PostgresSaver."
}
