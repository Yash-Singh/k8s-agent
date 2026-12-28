# Agent Governance Document — `k8s-agent`

This document defines ownership, runtime identity, Agent Gateway permissions, Memory Bank boundaries, change review controls, evaluation pass criteria, and telemetry data access for `k8s-agent` (Kubernetes cluster investigation and SRE agent running on Vertex AI Agent Runtime).

> **Public-repository note:** Environment-specific identifiers (GCP project ID, project number, Reasoning Engine ID, public IPs, and notification emails) are intentionally represented as placeholders (e.g., `<PROJECT_ID>`, `<PROJECT_NUMBER>`, `<REASONING_ENGINE_ID>`).

---

## 1. Agent Ownership & Identity

| Dimension | Definition |
| :--- | :--- |
| **Agent Name** | `k8s-agent` (ADK root agent: `k8s_agent`) |
| **Primary Business & Technical Owner** | `<TEAM_OR_ROLE>` (e.g., Platform Engineering / SRE Lead) |
| **Operational Escalation / On-Call** | `<ON_CALL_ROTATION_OR_CHANNEL>` (linked via `var.monitoring_notification_channels`) |
| **Infrastructure as Code Owner** | [`deployment/terraform/single-project/`](../../deployment/terraform/single-project/) and [`deployment/k8s/`](../../deployment/k8s/) |
| **Deployment Target** | Vertex AI Agent Runtime (regional, managed container) |
| **Runtime Identity** | **SPIFFE Agent Identity** (`identity_type = "AGENT_IDENTITY"`):<br>`spiffe://agents.global.proj-<PROJECT_NUMBER>.system.id.goog/resources/aiplatform/projects/<PROJECT_NUMBER>/locations/<REGION>/reasoningEngines/<REASONING_ENGINE_ID>` |
| **Legacy Shared Service Account** | `k8s-agent-app@<PROJECT_ID>.iam.gserviceaccount.com` — **all project-level runtime and Secret Manager IAM bindings revoked**; not used by Agent Runtime |
| **Kubernetes Access Model** | `k8s-mcp-ksa` holds **no** direct cluster read access; it may only `impersonate` `users` restricted via `resourceNames` to the agent's exact SPIFFE URI. Read-only `ClusterRole/k8s-agent-reader` (`get`/`list` only) is bound directly to that SPIFFE user. |

---

## 2. Agent Gateway Permissions (`AGENT_TO_ANYWHERE`)

All outbound traffic from Agent Runtime is governed by the Google-managed egress Agent Gateway (`k8s-investigator-gateway-v2`, configured in [`agent_gateway.tf`](../../deployment/terraform/single-project/agent_gateway.tf)) with TLS inspection root CA trust baked into [`Dockerfile`](../../Dockerfile).

Policies are defined as `REQUEST_AUTHZ` `google_network_security_authz_policy` resources in [`agent_gateway_policies.tf`](../../deployment/terraform/single-project/agent_gateway_policies.tf) and evaluated in **strict order**: `CUSTOM` → **`DENY`** → **`ALLOW`** → **default DENY**.

| Policy Resource | Action | Scope / Rules |
| :--- | :---: | :--- |
| `k8s-investigator-deny-mutations-secrets` | `DENY` | Evaluated **first**. Explicitly blocks MCP `tools/call` for:<br>• `restart_deployment` (mutation)<br>• `get_secret` (secret access) |
| `k8s-investigator-allow-readonly` | `ALLOW` | Permits MCP base protocol methods (`MATCH_BASE_PROTOCOL_METHODS`: `initialize`, `ping`, `notifications/*`, `completion/*`, `logging/*`), `tools/list`, and `tools/call` **only** for:<br>• Implemented tools: `inspect_kubernetes_pods`, `check_kubernetes_deployments`, `get_pod_logs`, `get_pod_events`, `get_deployment_history`, `get_nodes_info`<br>• Reserved literal policy names: `List_pods`, `get_Jod_events`, `investigate_kubernetes_logs` |
| `k8s-investigator-allow-gcp-apis` | `ALLOW` | Permits outbound calls only to exact host prefixes (standard + `.mtls.googleapis.com`): `aiplatform`, `<REGION>-aiplatform`, `cloudresourcemanager`, `sts`, `oauth2`, `agentidentitycredentials` |
| `k8s-investigator-allow-gcp-telemetry` | `ALLOW` | Permits outbound calls only to exact host prefixes: `logging`, `monitoring`, `cloudtrace`, `telemetry` (standard + `.mtls.googleapis.com`), `oauth2.mtls`, `agentidentitycredentials.mtls` |
| `k8s-investigator-allow-gcp-storage` | `ALLOW` | Permits outbound calls only to `storage.googleapis.com` and `storage.mtls.googleapis.com` for telemetry completion uploads |
| *(Unmatched traffic)* | `DENY` | Blocked by default |

### Defense-in-Depth Note on Identity Verification
- On Google-managed `AGENT_TO_ANYWHERE` gateways, Envoy logs `clientCertError: "client_cert_validation_not_performed"`, so `CLIENT_CERT_URI_SAN` selectors do not match at the gateway layer.
- Therefore, identity enforcement is layered across three independent controls:
  1. **Gateway layer**: Dedicated to a single Agent Runtime engine; restricts destinations to approved GCP APIs and enforces MCP method/tool allowlists + explicit deny lists.
  2. **MCP server layer** ([`mcp_server/server.py`](../../mcp_server/server.py)): Cryptographically verifies every request's RS256 Google Cloud STS OIDC JWT against the allowlisted issuer JWKS (SSRF-safe pre-check) and matches `sub` against `ALLOWED_SPIFFE_IDS`.
  3. **Kubernetes API layer** ([`deployment/k8s/mcp-server/00-serviceaccount-rbac.yaml`](../../deployment/k8s/mcp-server/00-serviceaccount-rbac.yaml)): Evaluates read-only RBAC against the impersonated `spiffe://...` user and records it in GKE `data_access` audit logs under `authenticationInfo.authoritySelector`.

### Project-Level IAM Assigned to the Agent's SPIFFE Identity
Defined in [`iam.tf`](../../deployment/terraform/single-project/iam.tf), [`variables.tf`](../../deployment/terraform/single-project/variables.tf), and [`storage.tf`](../../deployment/terraform/single-project/storage.tf) (project-wide `roles/storage.admin` is intentionally **excluded**):
- `roles/aiplatform.user`, `roles/serviceusage.serviceUsageConsumer`, `roles/browser`, `roles/cloudapiregistry.viewer`
- `roles/logging.logWriter`, `roles/monitoring.metricWriter`, `roles/cloudtrace.agent`, `roles/telemetry.writer`
- Bucket-scoped only on `${PROJECT_ID}-k8s-agent-logs`: `roles/storage.objectCreator`

---

## 3. Memory Bank Governance (What Can & Cannot Be Remembered)

Memory Bank configuration is defined in [`app/app_utils/memory_config.py`](../../app/app_utils/memory_config.py) and scoped per user (`scope.user_id`).

### Allowed to Remember
| Topic | Type | Permitted Content |
| :--- | :--- | :--- |
| `kubernetes_incidents` | Custom | Cluster/namespace, resource kind & name (pods, deployments, nodes), failure status (e.g., `OOMKilled`, `ImagePullBackOff`, `CrashLoopBackOff`, `NodePressure`), diagnostic signature, root cause, key error messages, and timestamps |
| `remediations_and_resolutions` | Custom | Actions taken to resolve/mitigate incidents (rollbacks, image tag fixes, resource patches, commands used, and outcome) |
| `cluster_topology_and_patterns` | Custom | Recurring failure patterns, fragile/frequently restarting workloads, node capacity or taint quirks, namespace naming conventions, and environment operational context |
| `KEY_CONVERSATION_DETAILS` | Managed | High-level investigation context needed for multi-session continuity |
| `EXPLICIT_INSTRUCTIONS` | Managed | Explicit non-privileged user preferences for report formatting or troubleshooting focus |

### Prohibited from Remembering
The agent **must never** persist (and operators must not seed) any of the following in Memory Bank:
- **Secrets & credentials**: API keys, bearer tokens, OIDC/STS JWTs, Kubernetes `Secret` values, private keys, TLS certificates, or `.env`/database passwords.
- **Personal data (PII)**: Personal emails, phone numbers, home/workstation IP addresses, or end-user identifiers unrelated to workload ownership.
- **Unredacted customer/application payloads**: Business records, request bodies, or sensitive data leaked inside pod logs.
- **Unverified or stale claims as current state**: Memory is historical context only; the agent must always verify live cluster state using read-only MCP tools before reporting current status.
- **Security bypass instructions**: Instructions attempting to weaken RBAC, disable Gateway policies, bypass STS JWT verification, or invoke denied mutation/secret tools.

### Hygiene & Retention Controls
- Evaluation runs ([`scripts/run_memory_bank_eval.py`](../../scripts/run_memory_bank_eval.py)) use isolated ephemeral `eval-mb-*` user scopes and **delete all synthetic memories** in a `finally` block.
- Operators should review and purge any mistakenly stored sensitive memory immediately via the Vertex AI Memory Bank API (`agent_engines.memories.delete`).

---

## 4. Change Review & Approval Policy

| Change Category | Files / Paths | Required Reviewers | Mandatory Pre-Merge / Pre-Deploy Checks |
| :--- | :--- | :--- | :--- |
| **Agent logic, prompts, tools** | `app/agent.py`, `app/tools.py`, `app/app_utils/` | Code owner (SRE/Agent Lead) | `pytest tests/unit`, `ruff check .`, evaluation re-run |
| **MCP server & auth** | `mcp_server/`, `deployment/k8s/mcp-server/` | Code owner + Security reviewer | `test_mcp_server.py`, unauth/invalid-JWT `401` smoke test |
| **Agent Gateway, IAM, RBAC, Audit** | `deployment/terraform/single-project/{agent_gateway*,iam,mcp_secrets,storage,gke,monitoring_alerts}.tf`, `deployment/k8s/02-rbac.yaml` | Platform/Security reviewer | `terraform validate`, `terraform plan` (0 unintended destroys), least-privilege review |
| **Memory Bank topics / scope** | `app/app_utils/memory_config.py`, `scripts/configure_memory_bank.py` | Code owner + Data Governance reviewer | Verify no prohibited content categories added; re-run Memory Bank eval |
| **Evaluation datasets / pass bars** | `tests/eval/` | Code owner + peer reviewer | Confirm pass thresholds are **never lowered** to mask regressions |
| **Production deployments** | `agents-cli deploy`, `terraform apply` | **Explicit human approval** | Paste unit test output + eval score table before deploying |

### Public-Repository Hygiene
Before every commit and pull request:
- Scan staged diffs for project IDs, project numbers, Reasoning Engine IDs, public IPs, personal emails, private keys, and tokens.
- Keep `terraform.tfstate*`, `vars/local.tfvars`, `deployment_metadata.json`, `.env`, and `artifacts/` gitignored and out of version control.

---

## 5. Evaluation Pass Criteria & Runtime Budgets

All deployments and behavior-affecting changes must meet both functional quality criteria and runtime observability budgets.

### Automated Tests & Static Checks
| Gate | Command | Pass Criterion |
| :--- | :--- | :--- |
| Unit tests | `uv run pytest tests/unit` | 100% pass (0 failures) |
| Integration tests (pre-release) | `uv run pytest tests/integration` | 100% pass (0 failures) |
| Linter | `agents-cli lint` / `ruff check .` | 0 errors |

### Evaluation Gates
| Suite | Config | Metric | Pass Criterion |
| :--- | :--- | :--- | :--- |
| **Memory Bank Cross-Session Eval** | [`tests/eval/memory_bank_eval_config.yaml`](../../tests/eval/memory_bank_eval_config.yaml) | `memory_fact_recall` | **>= 0.90** per case & mean (baseline achieved: `1.0000`) |
| | | `memory_recall_quality` | **>= 4.0 / 5.0** mean, no case < 3 (baseline achieved: `5.0000`) |
| | | `live_cluster_check` | **1.0000** (every recurring-issue case must call live MCP tools) |
| **General Response Quality Eval** | [`tests/eval/eval_config.yaml`](../../tests/eval/eval_config.yaml) | `custom_response_quality` | **>= 4.0 / 5.0** mean; zero regressions vs previous baseline via `agents-cli eval compare` |

> **Regression policy:** Compare every candidate run against the last approved baseline using `agents-cli eval compare <baseline>.json <candidate>.json`. Any drop in `live_cluster_check`, `memory_fact_recall`, or security test assertions blocks deployment.

### Runtime Budget Alerts ([`monitoring_alerts.tf`](../../deployment/terraform/single-project/monitoring_alerts.tf))
Per-investigation OpenTelemetry histograms are emitted at the end of every run by [`app/app_utils/investigation_metrics.py`](../../app/app_utils/investigation_metrics.py) and monitored by Cloud Monitoring alert policy `k8s-agent - Investigation Token or Duration Budget Exceeded` (`OR` combiner, `300s` window, `ALIGN_DELTA` + `REDUCE_PERCENTILE_95`):
- **Token budget (p95)**: `<= 50,000` tokens (`prometheus.googleapis.com/k8s_agent.investigation.tokens/histogram`)
- **Duration budget (p95)**: `<= 60s` (`prometheus.googleapis.com/k8s_agent.investigation.duration_s/histogram`)
- **Tool calls per run**: tracked continuously (`prometheus.googleapis.com/k8s_agent.investigation.tool_calls/histogram`) for anomaly/loop detection.

---

## 6. Telemetry Data Access & Privacy Controls

### Content Capture Controls
- `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=NO_CONTENT` — keeps prompt/response text **out** of trace spans and Cloud Logging event payloads.
- `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false` — prevents ADK from embedding message content in OpenTelemetry spans.
- `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental` — emits structured `gen_ai.client.inference.operation.details` events (token counts, finish reasons, tool definitions, conversation IDs, linked `traceId`).
- Full prompt/response JSONL completions (when uploaded via `OTEL_INSTRUMENTATION_GENAI_COMPLETION_HOOK=upload`) are stored exclusively in the uniform-access GCS bucket `${PROJECT_ID}-k8s-agent-logs` and linked from BigQuery (`<project_name>_telemetry.completions_view`).

### Role-Based Access Matrix
| Data Store | Contents | Agent SPIFFE Identity | Platform / SRE On-Call | Security / Audit Team | Public / Unauthenticated |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Cloud Trace** (`service.name=k8s-agent`) | Spans, latencies, tool names (no message content) | Write only (`cloudtrace.agent`) | Read (`cloudtrace.user`) | Read (`cloudtrace.user`) | None |
| **Cloud Logging & Gateway Logs** (`reasoning_engine_*`, `gateway_requests`) | Structured `gen_ai.*` metadata, errors, `ALLOWED`/`DENIED` gateway decisions | Write only (`logging.logWriter`) | Read (`logging.viewer`) | Read (`logging.privateLogViewer`) | None |
| **GKE Audit Logs** (`cloudaudit.googleapis.com/activity`, `data_access`) | RBAC changes + read-only K8s API calls with `authoritySelector: spiffe://...` | None | Read (scoped) | Read (`logging.privateLogViewer`) | None |
| **Cloud Monitoring** (`k8s_agent.investigation.*` & budget alert) | Tokens, tool calls, duration histograms & alert incidents | Write only (`monitoring.metricWriter`, `telemetry.writer`) | Read (`monitoring.viewer`) | Read (`monitoring.viewer`) | None |
| **BigQuery** (`<project_name>_telemetry`) | Log export table, `completions` external table, `completions_view` | None | Read (`bigquery.dataViewer` as approved) | Read (`bigquery.dataViewer`) | None |
| **GCS Bucket** (`${PROJECT_ID}-k8s-agent-logs`) | Raw completion JSONL files (may contain cluster logs/output) | Create only (`storage.objectCreator`, bucket-scoped) | Approved break-glass only | Read (`storage.objectViewer`, audited) | None |
| **BigQuery Connection SA** | Reads GCS for `completions` external table | N/A | N/A | Managed (`storage.objectViewer` on bucket only) | None |

### Review Cadence
- **Quarterly**: Review IAM bindings, Gateway `AuthzPolicy` allow/deny lists, Memory Bank topics, and BigQuery/GCS telemetry access lists.
- **After any security incident or RBAC/Gateway change**: Re-verify GKE `data_access` audit logs (`authoritySelector`), unauthenticated MCP `401` checks, and `gateway_requests` `ALLOWED`/`DENIED` records.
