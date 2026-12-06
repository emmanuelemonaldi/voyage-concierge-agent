#!/usr/bin/env bash
set -euo pipefail

# Deploy Voyage Concierge Agent to Vertex AI Agent Runtime using agents-cli.
# Requires GOOGLE_CLOUD_PROJECT and AGENT_RUNTIME_LOCATION in your environment.

: "${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT before deploying}"
AGENT_RUNTIME_LOCATION="${AGENT_RUNTIME_LOCATION:-us-central1}"
SERVICE_NAME="${SERVICE_NAME:-voyage-concierge-agent}"

echo "Running unit tests and golden regression evaluation before deploy..."
pytest
python3 -m eval.run_eval

echo "Deploying ${SERVICE_NAME} to Vertex AI Agent Runtime (${AGENT_RUNTIME_LOCATION})..."
agents-cli deploy \
  --project "${GOOGLE_CLOUD_PROJECT}" \
  --region "${AGENT_RUNTIME_LOCATION}" \
  --service-name "${SERVICE_NAME}" \
  --source-dir "." \
  --entrypoint "voyage_concierge.agent:root_agent" \
  --enable-telemetry
