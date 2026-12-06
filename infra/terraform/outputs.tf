output "agent_service_account_email" {
  description = "Least-privilege service account email assigned to Agent Runtime."
  value       = google_service_account.voyage_agent_sa.email
}

output "firestore_database_name" {
  description = "Provisioned Firestore Native database name."
  value       = google_firestore_database.voyage_state.name
}

output "booking_partner_secret_resource" {
  description = "Secret Manager resource name for the synthetic partner API key."
  value       = google_secret_manager_secret.booking_partner_api_key.name
}
