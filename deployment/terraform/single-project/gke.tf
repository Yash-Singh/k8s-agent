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
  # Default to a single zone (<region>-b) so we get a regional HA control plane
  # while keeping node count (and cost) to a single zone.
  gke_node_locations = length(var.gke_node_locations) > 0 ? var.gke_node_locations : ["${var.region}-b"]

  # Least-privilege IAM roles for the dedicated GKE node service account.
  gke_node_sa_roles = [
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/monitoring.viewer",
    "roles/stackdriver.resourceMetadata.writer",
    "roles/artifactregistry.reader",
  ]
}

# ==============================================================================
# Dedicated Least-Privilege Service Account for GKE Nodes
# ==============================================================================
resource "google_service_account" "gke_nodes_sa" {
  account_id   = "${var.project_name}-gke-nodes"
  display_name = "${var.project_name} GKE Node Service Account"
  project      = var.project_id

  depends_on = [google_project_service.services]
}

resource "google_project_iam_member" "gke_nodes_sa_roles" {
  for_each = toset(local.gke_node_sa_roles)

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.gke_nodes_sa.email}"
}

# ==============================================================================
# Private GKE Standard Cluster (Regional HA Control Plane, VPC-Native)
# ==============================================================================
resource "google_container_cluster" "primary" {
  name     = var.gke_cluster_name
  location = var.region
  project  = var.project_id

  # Pin the initial default pool to the chosen zone(s) so Terraform only creates
  # 1 temporary node before removing it in favor of the managed node pool below.
  node_locations           = local.gke_node_locations
  remove_default_node_pool = true
  initial_node_count       = 1

  deletion_protection = var.gke_deletion_protection

  # Unified custom VPC and GKE subnet from network.tf (Option B)
  network    = google_compute_network.custom_vpc.id
  subnetwork = google_compute_subnetwork.gke_subnet.id

  networking_mode = "VPC_NATIVE"
  ip_allocation_policy {
    cluster_secondary_range_name  = var.gke_pods_cidr_name
    services_secondary_range_name = var.gke_services_cidr_name
    stack_type                    = "IPV4"
  }

  # GKE Dataplane V2 (eBPF) with native NetworkPolicy enforcement
  datapath_provider = "ADVANCED_DATAPATH"

  # Private nodes with no external IPs; outbound egress flows via Cloud NAT.
  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = var.gke_enable_private_endpoint
    master_ipv4_cidr_block  = var.gke_master_ipv4_cidr_block

    master_global_access_config {
      enabled = true
    }
  }

  # Lock down public control plane access. When gke_authorized_networks is empty,
  # all external IPs are blocked by default until added via vars/local.tfvars.
  master_authorized_networks_config {
    gcp_public_cidrs_access_enabled = false

    dynamic "cidr_blocks" {
      for_each = var.gke_authorized_networks
      content {
        cidr_block   = cidr_blocks.value.cidr_block
        display_name = cidr_blocks.value.display_name
      }
    }
  }

  # Workload Identity Federation for GKE
  workload_identity_config {
    workload_pool = "${var.project_id}.svc.id.goog"
  }

  release_channel {
    channel = "REGULAR"
  }

  enable_shielded_nodes = true

  security_posture_config {
    mode               = "BASIC"
    vulnerability_mode = "VULNERABILITY_BASIC"
  }

  addons_config {
    http_load_balancing {
      disabled = false
    }
    horizontal_pod_autoscaling {
      disabled = false
    }
    gce_persistent_disk_csi_driver_config {
      enabled = true
    }
  }

  logging_config {
    enable_components = ["SYSTEM_COMPONENTS", "WORKLOADS"]
  }

  monitoring_config {
    enable_components = ["SYSTEM_COMPONENTS"]
    managed_prometheus {
      enabled = true
    }
  }

  depends_on = [
    google_project_service.services,
    google_compute_subnetwork.gke_subnet,
    google_compute_router_nat.nat_gateway,
    google_compute_firewall.gke_allow_internal,
    google_compute_firewall.gke_allow_master,
    google_compute_firewall.gke_allow_health_checks,
  ]
}

# ==============================================================================
# Separately Managed Primary Node Pool (Single-Zone Autoscaling)
# ==============================================================================
resource "google_container_node_pool" "primary_nodes" {
  name           = "${var.gke_cluster_name}-primary-pool"
  project        = var.project_id
  location       = var.region
  node_locations = local.gke_node_locations
  cluster        = google_container_cluster.primary.name

  initial_node_count = var.gke_min_nodes

  autoscaling {
    min_node_count  = var.gke_min_nodes
    max_node_count  = var.gke_max_nodes
    location_policy = "BALANCED"
  }

  management {
    auto_repair  = true
    auto_upgrade = true
  }

  node_config {
    machine_type    = var.gke_machine_type
    disk_size_gb    = var.gke_disk_size_gb
    disk_type       = "pd-balanced"
    service_account = google_service_account.gke_nodes_sa.email

    # IAM on gke_nodes_sa governs node permissions; cloud-platform scope is
    # recommended alongside a dedicated least-privilege service account.
    oauth_scopes = [
      "https://www.googleapis.com/auth/cloud-platform",
    ]

    # Required for Workload Identity on pods scheduled onto these nodes.
    workload_metadata_config {
      mode = "GKE_METADATA"
    }

    shielded_instance_config {
      enable_secure_boot          = true
      enable_integrity_monitoring = true
    }

    metadata = {
      disable-legacy-endpoints = "true"
    }

    labels = {
      environment = "prod"
      managed-by  = "terraform"
    }

    tags = ["gke-node", var.gke_cluster_name]
  }

  depends_on = [
    google_project_iam_member.gke_nodes_sa_roles,
  ]
}

# ==============================================================================
# Workload Identity IAM Binding (Kubernetes SA -> GCP Application SA)
# Annotate your KSA with:
#   iam.gke.io/gcp-service-account: <app_sa_email>
# ==============================================================================
resource "google_service_account_iam_member" "workload_identity_user" {
  service_account_id = google_service_account.app_sa.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project_id}.svc.id.goog[${var.gke_workload_namespace}/${var.gke_workload_ksa_name}]"

  # Wait for cluster creation so the <project_id>.svc.id.goog pool exists.
  depends_on = [google_container_cluster.primary]
}
