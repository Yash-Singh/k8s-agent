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

locals {
  allowed_readonly_mcp_tools = [
    # Actual read-only MCP tools implemented in app/tools.py & mcp_server/server.py
    "inspect_kubernetes_pods",
    "check_kubernetes_deployments",
    "get_pod_logs",
    "get_pod_events",
    "get_deployment_history",
    "get_nodes_info",
    # Additional literal tool names requested in policy scope
    "List_pods",
    "get_Jod_events",
    "investigate_kubernetes_logs",
  ]

  denied_mcp_tools = [
    "restart_deployment",
    "get_secret",
  ]

  # Google Cloud APIs required by Agent Runtime itself (Gemini, sessions,
  # Memory Bank, project metadata, STS OIDC minting, and observability).
  # Includes both .googleapis.com and .mtls.googleapis.com endpoints because
  # Agent Runtime uses mTLS Google API endpoints over the egress gateway.
  allowed_gcp_core_hosts = [
    "aiplatform.googleapis.com",
    "aiplatform.mtls.googleapis.com",
    "us-east1-aiplatform.googleapis.com",
    "us-east1-aiplatform.mtls.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "cloudresourcemanager.mtls.googleapis.com",
    "sts.googleapis.com",
    "sts.mtls.googleapis.com",
    "oauth2.googleapis.com",
    "agentidentitycredentials.googleapis.com",
  ]

  allowed_gcp_telemetry_hosts = [
    "logging.googleapis.com",
    "logging.mtls.googleapis.com",
    "monitoring.googleapis.com",
    "monitoring.mtls.googleapis.com",
    "cloudtrace.googleapis.com",
    "cloudtrace.mtls.googleapis.com",
    "telemetry.googleapis.com",
    "telemetry.mtls.googleapis.com",
    "oauth2.mtls.googleapis.com",
    "agentidentitycredentials.mtls.googleapis.com",
  ]
}

# NOTE: On Google-managed AGENT_TO_ANYWHERE gateways, Envoy logs show
# clientCertError="client_cert_validation_not_performed" so CLIENT_CERT_URI_SAN
# does not match at the gateway layer. The gateway is dedicated to the single
# Agent Runtime engine (var.agent_spiffe_uri), and cryptographic SPIFFE identity
# verification is enforced per-request by k8s-mcp-server (STS OIDC JWT + K8s RBAC).

# Explicit DENY policy (evaluated before ALLOW policies):
# Blocks mutating and secret-access MCP tools on k8s-investigator-gateway.
resource "google_network_security_authz_policy" "k8s_investigator_deny_mutations_secrets" {
  provider       = google-beta
  project        = var.project_id
  location       = var.region
  name           = "k8s-investigator-deny-mutations-secrets"
  description    = "Explicitly deny mutation (restart_deployment) and secret (get_secret) MCP tools on k8s-investigator-gateway"
  policy_profile = "REQUEST_AUTHZ"
  action         = "DENY"

  target {
    resources = [
      google_network_services_agent_gateway.k8s_investigator.id,
    ]
  }

  http_rules {
    to {
      operations {
        mcp {
          base_protocol_methods_option = "SKIP_BASE_PROTOCOL_METHODS"
          methods {
            name = "tools/call"
            dynamic "params" {
              for_each = local.denied_mcp_tools
              content {
                exact = params.value
              }
            }
          }
        }
      }
    }
  }

  depends_on = [google_network_services_agent_gateway.k8s_investigator]
}

# Least-privilege ALLOW policy (default-deny for anything not matched):
# Permits only base MCP protocol methods, tools/list, and approved read-only tools/call.
resource "google_network_security_authz_policy" "k8s_investigator_allow_readonly" {
  provider       = google-beta
  project        = var.project_id
  location       = var.region
  name           = "k8s-investigator-allow-readonly"
  description    = "Allow only read-only Kubernetes MCP tools on k8s-investigator-gateway (default deny otherwise)"
  policy_profile = "REQUEST_AUTHZ"
  action         = "ALLOW"

  target {
    resources = [
      google_network_services_agent_gateway.k8s_investigator.id,
    ]
  }

  http_rules {
    to {
      operations {
        mcp {
          base_protocol_methods_option = "MATCH_BASE_PROTOCOL_METHODS"
          methods {
            name = "tools/list"
          }
          methods {
            name = "tools/call"
            dynamic "params" {
              for_each = local.allowed_readonly_mcp_tools
              content {
                exact = params.value
              }
            }
          }
        }
      }
    }
  }

  depends_on = [google_network_security_authz_policy.k8s_investigator_deny_mutations_secrets]
}

# Dedicated policies allowing non-MCP egress only to required Google Cloud APIs
# (both standard and .mtls.googleapis.com endpoints; split due to the 10-host
# limit per AuthzPolicy).
resource "google_network_security_authz_policy" "k8s_investigator_allow_gcp_apis" {
  provider       = google-beta
  project        = var.project_id
  location       = var.region
  name           = "k8s-investigator-allow-gcp-apis"
  description    = "Allow egress from k8s-investigator-gateway only to required Google Cloud core/AI/auth APIs"
  policy_profile = "REQUEST_AUTHZ"
  action         = "ALLOW"

  target {
    resources = [
      google_network_services_agent_gateway.k8s_investigator.id,
    ]
  }

  http_rules {
    to {
      operations {
        dynamic "hosts" {
          for_each = local.allowed_gcp_core_hosts
          content {
            prefix = hosts.value
          }
        }
      }
    }
  }

  depends_on = [google_network_security_authz_policy.k8s_investigator_allow_readonly]
}

resource "google_network_security_authz_policy" "k8s_investigator_allow_gcp_telemetry" {
  provider       = google-beta
  project        = var.project_id
  location       = var.region
  name           = "k8s-investigator-allow-gcp-telemetry"
  description    = "Allow egress from k8s-investigator-gateway only to required Google Cloud telemetry/auth mTLS APIs"
  policy_profile = "REQUEST_AUTHZ"
  action         = "ALLOW"

  target {
    resources = [
      google_network_services_agent_gateway.k8s_investigator.id,
    ]
  }

  http_rules {
    to {
      operations {
        dynamic "hosts" {
          for_each = local.allowed_gcp_telemetry_hosts
          content {
            prefix = hosts.value
          }
        }
      }
    }
  }

  depends_on = [google_network_security_authz_policy.k8s_investigator_allow_gcp_apis]
}

# Allow egress to Cloud Storage endpoints for GenAI completion uploads (prompt-response telemetry).
resource "google_network_security_authz_policy" "k8s_investigator_allow_gcp_storage" {
  provider       = google-beta
  project        = var.project_id
  location       = var.region
  name           = "k8s-investigator-allow-gcp-storage"
  description    = "Allow egress from k8s-investigator-gateway to Cloud Storage for telemetry completion uploads"
  policy_profile = "REQUEST_AUTHZ"
  action         = "ALLOW"

  target {
    resources = [
      google_network_services_agent_gateway.k8s_investigator.id,
    ]
  }

  http_rules {
    to {
      operations {
        hosts {
          prefix = "storage.googleapis.com"
        }
        hosts {
          prefix = "storage.mtls.googleapis.com"
        }
      }
    }
  }

  depends_on = [google_network_security_authz_policy.k8s_investigator_allow_gcp_apis]
}

output "agent_gateway_allow_policy_id" {
  description = "Resource ID of the least-privilege ALLOW AuthzPolicy"
  value       = google_network_security_authz_policy.k8s_investigator_allow_readonly.id
}

output "agent_gateway_deny_policy_id" {
  description = "Resource ID of the explicit DENY AuthzPolicy"
  value       = google_network_security_authz_policy.k8s_investigator_deny_mutations_secrets.id
}

output "agent_gateway_gcp_apis_policy_id" {
  description = "Resource ID of the Google Cloud API egress ALLOW AuthzPolicy"
  value       = google_network_security_authz_policy.k8s_investigator_allow_gcp_apis.id
}
