output "cloud_run_service_uri" {
  value       = module.compute.service_uri
  description = "Deployed Cloud Run v2 API URL."
}

output "runtime_service_account" {
  value       = module.security.service_account_email
  description = "Least-privilege Service Account bound to Cloud Run."
}

output "cloudsql_connection_name" {
  value       = module.database.instance_connection_name
  description = "Cloud SQL PostgreSQL connection string for LangGraph checkpointer."
}
