# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# ==============================================================================
# Secret Manager secret for authenticating Agent Runtime -> GKE MCP Server
# The generated value is stored only in GCP Secret Manager and local tfstate.
# ==============================================================================
resource "random_password" "mcp_api_key" {
  length  = 48
  special = false
}

resource "google_secret_manager_secret" "mcp_api_key" {
  secret_id = "${var.project_name}-mcp-api-key"
  project   = var.project_id

  replication {
    auto {}
  }

  depends_on = [google_project_service.services]
}

resource "google_secret_manager_secret_version" "mcp_api_key" {
  secret      = google_secret_manager_secret.mcp_api_key.id
  secret_data = random_password.mcp_api_key.result
}

# Allow the agent's SPIFFE Agent Identity and platform service agents to read the MCP secret
resource "google_secret_manager_secret_iam_member" "agent_identity_mcp_secret" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.mcp_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "principal://${google_vertex_ai_reasoning_engine.app.spec[0].effective_identity}"
}

resource "google_secret_manager_secret_iam_member" "vertex_sa_mcp_secret" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.mcp_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_project_service_identity.vertex_sa.member
}

# Agent Runtime platform-managed Reasoning Engine service agent (required for --secrets)
resource "google_secret_manager_secret_iam_member" "reasoning_engine_sa_mcp_secret" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.mcp_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:service-${data.google_project.project.number}@gcp-sa-aiplatform-re.iam.gserviceaccount.com"
}

output "mcp_api_key_secret_id" {
  description = "Secret Manager secret ID storing the MCP Bearer token (value is not exported)"
  value       = google_secret_manager_secret.mcp_api_key.secret_id
}
