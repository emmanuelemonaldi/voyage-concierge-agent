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
  required_apis = toset([
    "aiplatform.googleapis.com",
    "agentregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "firestore.googleapis.com",
    "secretmanager.googleapis.com",
    "dlp.googleapis.com",
    "cloudtrace.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "telemetry.googleapis.com",
  ])

  agent_sa_roles = toset([
    "roles/aiplatform.user",
    "roles/datastore.user",
    "roles/secretmanager.secretAccessor",
    "roles/dlp.user",
    "roles/cloudtrace.agent",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
  ])
}

resource "google_project_service" "enabled_apis" {
  for_each           = local.required_apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# Dedicated least-privilege Service Account for the Voyage Concierge Agent Runtime
resource "google_service_account" "voyage_agent_sa" {
  account_id   = var.agent_service_account_id
  display_name = "Voyage Concierge Agent Runtime Service Account"
  description  = "Least-privilege identity for Vertex AI, Firestore, Secret Manager, DLP, and OTel Trace."
}

resource "google_project_iam_member" "voyage_agent_roles" {
  for_each = local.agent_sa_roles
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.voyage_agent_sa.email}"
}

# Persistent Session & Traveler Profile Database (Firestore Native)
resource "google_firestore_database" "voyage_state" {
  project     = var.project_id
  name        = var.firestore_database_name
  location_id = var.firestore_location
  type        = "FIRESTORE_NATIVE"

  depends_on = [google_project_service.enabled_apis]
}

# Secure Secret Manager secret container (value is populated out-of-band, never in Terraform state)
resource "google_secret_manager_secret" "booking_partner_api_key" {
  project   = var.project_id
  secret_id = var.booking_partner_secret_id

  replication {
    auto {}
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_secret_manager_secret_iam_member" "agent_secret_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.booking_partner_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.voyage_agent_sa.email}"
}
