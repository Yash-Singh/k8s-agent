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

output "gke_cluster_name" {
  description = "Name of the private GKE cluster"
  value       = google_container_cluster.primary.name
}

output "gke_cluster_location" {
  description = "Control plane location (region) of the private GKE cluster"
  value       = google_container_cluster.primary.location
}

output "gke_node_locations" {
  description = "Zones hosting the primary GKE node pool"
  value       = google_container_node_pool.primary_nodes.node_locations
}

output "gke_private_endpoint" {
  description = "Internal private IP endpoint of the GKE control plane"
  value       = google_container_cluster.primary.private_cluster_config[0].private_endpoint
}

output "gke_public_endpoint" {
  description = "Public IP endpoint of the GKE control plane (protected by master authorized networks)"
  value       = google_container_cluster.primary.private_cluster_config[0].public_endpoint
}

output "gke_cluster_ca_certificate" {
  description = "Base64-encoded CA certificate for the GKE cluster"
  value       = google_container_cluster.primary.master_auth[0].cluster_ca_certificate
  sensitive   = true
}

output "gke_node_pool_name" {
  description = "Name of the primary GKE node pool"
  value       = google_container_node_pool.primary_nodes.name
}

output "gke_node_service_account_email" {
  description = "Least-privilege service account email used by GKE nodes"
  value       = google_service_account.gke_nodes_sa.email
}

output "gke_workload_identity_pool" {
  description = "Workload Identity pool attached to the GKE cluster"
  value       = google_container_cluster.primary.workload_identity_config[0].workload_pool
}

output "gke_workload_identity_gcp_sa" {
  description = "GCP service account email bound via Workload Identity"
  value       = google_service_account.app_sa.email
}

output "gke_workload_identity_ksa_member" {
  description = "Kubernetes ServiceAccount IAM member bound to the GCP service account"
  value       = google_service_account_iam_member.workload_identity_user.member
}

output "gke_get_credentials_command" {
  description = "Command to configure kubectl credentials for the cluster"
  value       = "gcloud container clusters get-credentials ${google_container_cluster.primary.name} --region=${google_container_cluster.primary.location} --project=${var.project_id}"
}
