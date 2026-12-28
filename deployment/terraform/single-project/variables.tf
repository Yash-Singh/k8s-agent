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

variable "project_name" {
  type        = string
  description = "Project name used as a base for resource naming"
  default     = "k8s-agent"
}

variable "project_id" {
  type        = string
  description = "Google Cloud Project ID for resource deployment."
}

variable "region" {
  type        = string
  description = "Google Cloud region for resource deployment."
  default     = "us-east1"
}

variable "telemetry_logs_filter" {
  type        = string
  description = "Log Sink filter for capturing telemetry data. Captures logs with the `traceloop.association.properties.log_type` attribute set to `tracing`."
  default     = "labels.service_name=\"k8s-agent\" labels.type=\"agent_telemetry\""
}

variable "app_sa_roles" {
  description = "Least-privilege IAM roles assigned to the Agent Runtime SPIFFE Agent Identity"
  type        = list(string)
  default = [
    "roles/aiplatform.user",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/cloudtrace.agent",
    "roles/telemetry.writer",
    "roles/serviceusage.serviceUsageConsumer",
    "roles/browser",
    "roles/cloudapiregistry.viewer",
  ]
}

variable "gke_network_name" {
  type        = string
  description = "Name of the custom VPC network for private GKE"
  default     = "k8s-agent-gke-vpc"
}

variable "gke_subnet_name" {
  type        = string
  description = "Name of the subnetwork for GKE nodes"
  default     = "k8s-agent-gke-subnet"
}

variable "gke_subnet_cidr" {
  type        = string
  description = "Primary IP CIDR range for GKE nodes"
  default     = "10.20.0.0/20"
}

variable "gke_pods_cidr_name" {
  type        = string
  description = "Name of the secondary range for GKE pods"
  default     = "k8s-agent-gke-pods"
}

variable "gke_pods_cidr" {
  type        = string
  description = "Secondary IP CIDR range for GKE pods"
  default     = "10.48.0.0/14"
}

variable "gke_services_cidr_name" {
  type        = string
  description = "Name of the secondary range for GKE services"
  default     = "k8s-agent-gke-services"
}

variable "gke_services_cidr" {
  type        = string
  description = "Secondary IP CIDR range for GKE services"
  default     = "10.52.0.0/20"
}

variable "gke_master_ipv4_cidr_block" {
  type        = string
  description = "Master control plane IPv4 CIDR range for private GKE cluster"
  default     = "172.16.0.0/28"
}

variable "gke_cluster_name" {
  type        = string
  description = "Name of the private GKE cluster"
  default     = "k8s-agent-private-gke"
}

variable "gke_node_locations" {
  type        = list(string)
  description = "Zones for GKE node pools. Defaults to [<region>-b] for single-zone node cost with a regional HA control plane."
  default     = []
}

variable "gke_enable_private_endpoint" {
  type        = bool
  description = "When true, disables the public control plane endpoint so API access is VPC-only."
  default     = false
}

variable "gke_authorized_networks" {
  type = list(object({
    cidr_block   = string
    display_name = string
  }))
  description = "External CIDR blocks authorized to reach the GKE control plane endpoint (override in gitignored vars/local.tfvars)."
  default     = []
}

variable "gke_deletion_protection" {
  type        = bool
  description = "Whether to enable deletion protection on the GKE cluster (set true for production)."
  default     = false
}

variable "gke_machine_type" {
  type        = string
  description = "Machine type for the primary GKE node pool"
  default     = "e2-standard-2"
}

variable "gke_disk_size_gb" {
  type        = number
  description = "Boot disk size in GB for GKE nodes"
  default     = 50
}

variable "gke_min_nodes" {
  type        = number
  description = "Minimum number of nodes per zone in the primary node pool"
  default     = 1
}

variable "gke_max_nodes" {
  type        = number
  description = "Maximum number of nodes per zone in the primary node pool"
  default     = 3
}

variable "gke_workload_namespace" {
  type        = string
  description = "Kubernetes namespace for the Workload Identity-bound ServiceAccount"
  default     = "k8s-agent"
}

variable "gke_workload_ksa_name" {
  type        = string
  description = "Kubernetes ServiceAccount name bound to the GCP application service account via Workload Identity"
  default     = "k8s-agent-ksa"
}

variable "agent_framework" {
  description = "Framework label on the Agent Runtime deployment. The Google Cloud console reads it to pick a playground; override it when the container is not an ADK app."
  type        = string
  default     = "google-adk"
}

variable "agent_spiffe_uri" {
  description = "Existing Agent Runtime SPIFFE URI (spiffe://...) targeted by Agent Gateway AuthzPolicies (set in gitignored vars/local.tfvars)"
  type        = string
  default     = ""
}

variable "investigation_token_budget" {
  description = "Alert threshold for total tokens consumed per Kubernetes investigation run (p95)"
  type        = number
  default     = 50000
}

variable "investigation_duration_budget_s" {
  description = "Alert threshold for end-to-end duration in seconds per Kubernetes investigation run (p95)"
  type        = number
  default     = 60
}

variable "monitoring_notification_channels" {
  description = "Optional list of Cloud Monitoring notification channel resource names for investigation budget alerts"
  type        = list(string)
  default     = []
}
