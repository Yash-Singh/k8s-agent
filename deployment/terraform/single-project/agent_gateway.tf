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

# Google-managed egress Agent Gateway governing outbound traffic from Agent Runtime.
resource "google_network_services_agent_gateway" "k8s_investigator" {
  provider    = google-beta
  project     = var.project_id
  location    = var.region
  name        = "k8s-investigator-gateway-v2"
  description = "Google-managed egress Agent Gateway governing outbound agent traffic"

  google_managed {
    governed_access_path = "AGENT_TO_ANYWHERE"
  }

  depends_on = [google_project_service.services]
}

output "agent_gateway_id" {
  description = "Full resource name of the k8s-investigator-gateway-v2 Agent Gateway"
  value       = google_network_services_agent_gateway.k8s_investigator.id
}

output "agent_gateway_card" {
  description = "Agent Gateway output metadata (mTLS endpoint, public root certificates, service extensions SA)"
  value       = google_network_services_agent_gateway.k8s_investigator.agent_gateway_card
}
