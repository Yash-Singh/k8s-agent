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

# Cloud Monitoring alert policy firing whenever Kubernetes investigation runs
# exceed either the token budget or the duration budget.
resource "google_monitoring_alert_policy" "investigation_budget_alert" {
  project               = var.project_id
  display_name          = "${var.project_name} - Investigation Token or Duration Budget Exceeded"
  combiner              = "OR"
  notification_channels = var.monitoring_notification_channels

  documentation {
    mime_type = "text/markdown"
    content   = <<-EOT
      One or more `${var.project_name}` Kubernetes investigation runs exceeded the configured budget:
      - **Token budget (p95)**: > `${var.investigation_token_budget}` tokens (`prometheus.googleapis.com/k8s_agent.investigation.tokens/histogram`)
      - **Duration budget (p95)**: > `${var.investigation_duration_budget_s}s` (`prometheus.googleapis.com/k8s_agent.investigation.duration_s/histogram`)

      Inspect Cloud Trace (`service.name="k8s-agent"`) and Agent Runtime logs to identify expensive LLM turns or slow MCP tool calls.
    EOT
  }

  conditions {
    display_name = "Investigation tokens p95 > ${var.investigation_token_budget}"

    condition_threshold {
      filter          = "metric.type = \"prometheus.googleapis.com/k8s_agent.investigation.tokens/histogram\" AND resource.type = \"prometheus_target\""
      comparison      = "COMPARISON_GT"
      threshold_value = var.investigation_token_budget
      duration        = "0s"

      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_PERCENTILE_95"
      }

      trigger {
        count = 1
      }
    }
  }

  conditions {
    display_name = "Investigation duration p95 > ${var.investigation_duration_budget_s}s"

    condition_threshold {
      filter          = "metric.type = \"prometheus.googleapis.com/k8s_agent.investigation.duration_s/histogram\" AND resource.type = \"prometheus_target\""
      comparison      = "COMPARISON_GT"
      threshold_value = var.investigation_duration_budget_s
      duration        = "0s"

      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_DELTA"
        cross_series_reducer = "REDUCE_PERCENTILE_95"
      }

      trigger {
        count = 1
      }
    }
  }

  alert_strategy {
    auto_close = "1800s"
  }

  depends_on = [google_project_service.services]
}

output "investigation_budget_alert_policy_id" {
  description = "Resource name of the Cloud Monitoring alert policy for investigation budgets"
  value       = google_monitoring_alert_policy.investigation_budget_alert.name
}
