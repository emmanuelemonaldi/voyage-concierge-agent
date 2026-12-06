variable "project_id" {
  description = "Target Google Cloud project ID for deploying Voyage Concierge Agent."
  type        = string
}

variable "region" {
  description = "Primary GCP region for Vertex AI Agent Runtime."
  type        = string
  default     = "us-central1"
}

variable "firestore_location" {
  description = "Firestore Native database location (e.g., nam5 or eur3)."
  type        = string
  default     = "nam5"
}

variable "firestore_database_name" {
  description = "Firestore database name."
  type        = string
  default     = "(default)"
}

variable "agent_service_account_id" {
  description = "Account ID for the least-privilege agent runtime service account."
  type        = string
  default     = "voyage-concierge-sa"
}

variable "booking_partner_secret_id" {
  description = "Secret Manager secret ID for the synthetic booking partner API credential."
  type        = string
  default     = "voyage-booking-partner-api-key"
}
