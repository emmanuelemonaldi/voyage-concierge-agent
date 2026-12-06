# Voyage Concierge Agent

A **100% synthetic, production-architected multi-agent Travel & Dining Concierge** built with **Google Agent Development Kit (ADK)**, **Gemini 3 (Flash + Pro strategic routing)**, **Firestore**, **OpenTelemetry**, **Cloud DLP**, **Secret Manager**, and **Terraform**.

> **Disclaimer**: All flight schedules, fares, restaurants, and booking partner credentials are strictly synthetic demo data. No real bookings, payment charges, or external user data are processed.

---

## Architecture Overview

```mermaid
flowchart TD
    User["Traveler"] --> Coord["voyage_coordinator (LlmAgent · Flash)<br/>Constitution + Guardrails + Async Memory"]
    Coord --> Seq["itinerary_planning_pipeline (SequentialAgent)"]
    Seq --> Par["travel_research_pipeline (ParallelAgent)"]
    Par --> Flt["flight_specialist_agent (Flash)<br/>search_available_flights + cancellation policy"]
    Par --> Rst["restaurant_specialist_agent (Flash)<br/>search_curated_restaurants"]
    Par --> Arch["itinerary_architect_agent (Pro)<br/>Multi-constraint synthesis & trade-offs"]
    Coord --> Book["booking_execution_agent (Flash · HITL-Gated)<br/>create_pending_booking_proposal -> HITLGate -> execute_confirmed_*"]
    Coord -. "Async background task" .-> Mem["AsyncMemoryConsolidator -> Firestore"]
    Coord -. "Every turn & tool" .-> Obs["Structured JSON Logs (Intent vs Outcome)<br/>+ OpenTelemetry Trace + PII Redactor (Cloud DLP)"]
```

---

## AgentOps Code Review Matrix (95 / 95 Evidence Map)

| Category | Criterion | Code Evidence |
| :--- | :--- | :--- |
| **1. Tool & Interface Design** | Comprehensive Tool Docstrings | `voyage_concierge/tools/flight_tools.py`, `restaurant_tools.py`, `booking_tools.py`, `memory_tools.py` |
| | Descriptive Naming | `search_available_flights`, `check_flight_cancellation_policy`, `search_curated_restaurants`, `create_pending_booking_proposal`, `execute_confirmed_flight_booking`, `execute_confirmed_restaurant_reservation`, `save_traveler_preference_async`, `retrieve_traveler_profile` |
| | Explicit JSON Schemas | Strict Pydantic v2 `BaseModel` (`extra="forbid"`) in `voyage_concierge/schemas.py` |
| | Guided Error Handling | `ToolErrorResponse` with `error_code`, `recovery_instructions`, and `suggested_alternatives` across all tools |
| **2. Context & Memory** | Robust System Instructions | Formal Agent Constitutions in `voyage_concierge/prompts.py` |
| | History Compaction | `EventsCompactionConfig` + `ConversationHistoryCompactor` in `voyage_concierge/memory/compaction.py` |
| | Persistent Session State | `PersistentSessionStore` (Google Cloud Firestore + local fallback) in `voyage_concierge/memory/session_store.py` |
| | Async Memory Operations | Non-blocking `asyncio.create_task` `AsyncMemoryConsolidator` in `voyage_concierge/memory/async_memory.py` |
| **3. Orchestration & Logic** | Multi-Agent Patterns | ADK `Coordinator` (`LlmAgent`) + `SequentialAgent` + `ParallelAgent` in `voyage_concierge/agent.py` |
| | Strategic Model Routing | `ModelRouter` (`TaskComplexity` → `gemini-3-flash-preview` vs `gemini-3-pro-preview`) in `voyage_concierge/config/model_router.py` |
| | Guardrails & Policy Plugins | `VoyageSafetyPolicyPlugin` (prompt-injection defense, Model Armor hook, `self_evaluate_response`) in `voyage_concierge/guardrails/policy_plugin.py` |
| | Human-in-the-Loop Hooks | `HITLGate` + `before_tool_hook` halting `execute_confirmed_*` without a signed human `approval_token` in `voyage_concierge/guardrails/hitl.py` |
| **4. Observability & Tracing** | Structured JSON Logging | `CloudStructuredJsonFormatter` in `voyage_concierge/observability/logging.py` (zero `print()` statements) |
| | Intent vs. Outcome Capture | `log_agent_intent` (`before_tool_hook`) & `log_agent_outcome` (`after_tool_hook`) with `correlation_id` and `intent_matched` |
| | Distributed Tracing | OpenTelemetry `TracerProvider` + `CloudTraceSpanExporter` + W3C `trace_id`/`span_id` log correlation in `voyage_concierge/observability/tracing.py` |
| | PII Redaction | `PIIRedactor` (Google Cloud DLP + deterministic regex scrubber) wired into both logging and memory in `voyage_concierge/observability/pii_redactor.py` |
| **5. Infrastructure & CI/CD** | Automated Evaluation Suites | `eval/golden_dataset.json` (10 regression cases) + `eval/run_eval.py` + `tests/test_voyage_concierge.py` + `.github/workflows/ci.yml` |
| | Infrastructure as Code | `infra/terraform/` (GCP APIs, Firestore, Secret Manager, least-privilege IAM SA) + `deploy/deploy_agent.sh` (`agents-cli deploy`) |
| | Secure Secret Management | `SecretManagerClient` (Google Cloud Secret Manager, zero hardcoded API keys) in `voyage_concierge/config/secrets.py` |

---

## Quickstart (Local & Cloud Shell)

```bash
# 1. Clone repository
git clone https://github.com/<your-username>/voyage-concierge-agent.git
cd voyage-concierge-agent

# 2. Configure environment (never commit .env)
cp .env.example .env

# 3. Install dependencies with uv (or pip)
uv sync --extra dev

# 4. Run unit & integration tests
uv run pytest

# 5. Run golden regression evaluation suite
uv run python -m eval.run_eval
```

---

## Cloud Provisioning & Deployment

### 1. Provision GCP Infrastructure (Terraform)
```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your sandbox project_id
terraform init
terraform plan
terraform apply
```

### 2. Populate Secret Manager Secret (Out-of-Band)
```bash
echo -n "synthetic-partner-api-key" | \
  gcloud secrets versions add voyage-booking-partner-api-key --data-file=-
```

### 3. Deploy to Vertex AI Agent Runtime (`agents-cli`)
```bash
export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
export AGENT_RUNTIME_LOCATION="us-central1"
bash deploy/deploy_agent.sh
```
