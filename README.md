# Zero-Trust Kubernetes Investigation & SRE Agent

[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Google ADK](https://img.shields.io/badge/Google-ADK%20%26%20Agent%20Runtime-4285F4?logo=googlecloud&logoColor=white)](agents-cli-manifest.yaml)
[![Terraform](https://img.shields.io/badge/IaC-Terraform-7B42BC?logo=terraform&logoColor=white)](deployment/terraform/single-project/)
[![MCP](https://img.shields.io/badge/Protocol-MCP%20(Streamable%20HTTP)-000000)](mcp_server/server.py)

An autonomous, **zero-trust Kubernetes Site Reliability Engineering (SRE) agent** built with **Google Agent Development Kit (ADK)**, **Gemini**, **Model Context Protocol (MCP)**, **SPIFFE Agent Identity**, **Agent Gateway**, **Memory Bank**, **OpenTelemetry**, and **Terraform**.

The agent runs on **Vertex AI Agent Runtime**, routes all outbound traffic through a governed **Agent Gateway**, authenticates per request to an isolated read-only **MCP server** on a **private GKE cluster** using **SPIFFE OIDC tokens + Kubernetes user impersonation**, remembers past incidents across sessions, and emits full distributed traces, structured GenAI logs, and per-investigation budget metrics.

---

## Key Architectural Highlights

- **Zero-Trust SPIFFE Agent Identity**: Operates under a dedicated `AGENT_IDENTITY` (`spiffe://...`) with least-privilege IAM roles and zero shared service account keys or static API keys.
- **Cryptographic Auth & K8s Impersonation**: Every MCP request carries a fresh Google Cloud STS OIDC JWT; the MCP server verifies the `RS256` signature against allowlisted STS JWKS (SSRF-safe pre-check) and forwards `Impersonate-User: spiffe://...` to the private GKE API server. Kubernetes RBAC evaluates the agent's SPIFFE user directly—`k8s-mcp-ksa` holds zero cluster-read permissions of its own—and GKE `data_access` audit logs attribute every read under `authoritySelector`.
- **Governed Egress (`AGENT_TO_ANYWHERE`)**: Outbound traffic passes through a Google-managed **Agent Gateway** with TLS inspection CA trust and 5 `REQUEST_AUTHZ` `AuthzPolicy` resources enforcing explicit `DENY` on mutations/secrets (`restart_deployment`, `get_secret`), strict allowlists for read-only MCP tools and `.googleapis.com` / `.mtls.googleapis.com` endpoints, and default `DENY`.
- **Cross-Session Incident Memory**: Configured with **Agent Platform Memory Bank** (3 custom SRE topics + 2 managed topics) so the agent recalls past root causes and remediations while always verifying live cluster state.
- **End-to-End Observability & Budget Alerts**: Exports OpenTelemetry traces to **Cloud Trace**, structured `gen_ai.client.inference.operation.details` logs and completions to **Cloud Logging / GCS / BigQuery**, and custom per-run histograms (`tokens`, `tool_calls`, `duration_s`) to **Cloud Monitoring** with a Terraform-managed p95 budget alert policy.
- **Reproducible IaC & Governance**: All VPC networking, private GKE, Artifact Registry, Agent Gateway, AuthzPolicies, telemetry sinks, and Monitoring alerts are defined in Terraform alongside a public-repo-safe [Agent Governance Document](docs/governance/AGENT_GOVERNANCE.md).

---

## Architecture

```mermaid
flowchart LR
  User["User / SRE"] -->|"ADK / A2A HTTPS"| AR["Agent Runtime (k8s-agent)<br/>SPIFFE AGENT_IDENTITY<br/>Memory Bank (5 topics)"]

  AR -->|"All egress (mTLS + Root CA)"| AGW["Agent Gateway<br/>(AGENT_TO_ANYWHERE)<br/>5 AuthzPolicies (DENY -> ALLOW -> default DENY)"]

  AGW -->|"ALLOW: Gemini, Sessions, Memory Bank"| AI["Vertex AI & STS APIs<br/>(*.mtls.googleapis.com)"]
  AGW -->|"ALLOW: Traces, Logs, OTel Metrics"| OBS["Observability Stack<br/>Cloud Trace / Logging / Monitoring<br/>Alert Policy (p95 > 50k tok OR 60s)"]
  AGW -->|"ALLOW: JSONL Completions"| GCS["GCS Logs Bucket<br/>(objectCreator, bucket-scoped)"]
  GCS -->|"External Table"| BQ["BigQuery (k8s_agent_telemetry)<br/>stdout + completions + completions_view"]
  OBS -->|"Log Sink"| BQ

  AGW -->|"ALLOW: initialize, tools/list, read-only tools/call<br/>DENY: restart_deployment, get_secret"| MCP["GKE MCP Server<br/>RS256 STS JWKS Verify + ALLOWED_SPIFFE_IDS<br/>k8s-mcp-ksa (impersonate only)"]
  MCP -->|"Impersonate-User: spiffe://..."| GKE["Private GKE API<br/>RBAC: k8s-agent-spiffe-reader-binding<br/>ClusterRole: k8s-agent-reader (get/list)"]
  GKE -->|"Data Access Audit Log<br/>(authoritySelector: spiffe://...)"| OBS

  subgraph VPC["Custom VPC (private subnet + Cloud NAT + IAP SSH)"]
    GKE
    MCP
  end
```

---

## Read-Only Kubernetes Tools

Implemented in [`app/tools.py`](app/tools.py) and exposed remotely via Streamable HTTP MCP in [`mcp_server/server.py`](mcp_server/server.py):

| Tool | Purpose |
| :--- | :--- |
| `inspect_kubernetes_pods` | Lists pods across namespaces (with optional name filter), showing readiness, phase, restarts, and IPs. |
| `check_kubernetes_deployments` | Reports deployment desired/ready/up-to-date/available replica counts. |
| `get_nodes_info` | Inspects node readiness, pressure conditions (`MemoryPressure`, `DiskPressure`, `PIDPressure`), capacity/allocatable resources, OS/kubelet versions, and taints. |
| `get_pod_events` | Fetches and sorts lifecycle events (`BackOff`, `ImagePullBackOff`, `OOMKilling`, probe failures) with counts and timestamps. |
| `get_pod_logs` | Retrieves container logs with configurable `tail` lines and `previous=True` support for crashed containers. |
| `get_deployment_history` | Analyzes ReplicaSet rollout revisions and highlights container image or configuration changes. |

---

## Project Structure

```text
k8s-agent/
├── agents-cli-manifest.yaml       # agents-cli specification (Agent Runtime, A2A, Gateway CA)
├── Dockerfile                     # Agent Runtime container (with Agent Gateway root CA trust)
├── app/
│   ├── agent.py                   # ADK root_agent, MCP OIDC header_provider & callbacks
│   ├── tools.py                   # Read-only Kubernetes tools with per-call Impersonate-User
│   ├── fast_api_app.py            # FastAPI server (ADK SSE, A2A, OTel, optional CIDR allowlist)
│   └── app_utils/
│       ├── a2a.py                 # Agent-to-Agent (A2A) route integration
│       ├── investigation_metrics.py # OTel histograms (tokens, tool_calls, duration_s per run)
│       ├── memory_config.py       # Memory Bank custom & managed topic schema
│       ├── reasoning_engine_adapter.py # Agent Runtime API passthrough
│       └── services.py            # Session, artifact, and memory service wiring
├── mcp_server/
│   ├── server.py                  # Stateless FastMCP server with STS JWKS auth & impersonation
│   ├── Dockerfile                 # Non-root (UID 10001) minimal MCP server image
│   └── cloudbuild.yaml            # Cloud Build recipe for Artifact Registry
├── deployment/
│   ├── k8s/                       # Workload manifests & ClusterRole k8s-agent-reader
│   │   └── mcp-server/            # Impersonation RBAC, SPIFFE binding, Deployment & LB Service
│   └── terraform/
│       ├── shared/                # BigQuery log schema, completions SQL & placeholder source
│       └── single-project/        # VPC, NAT, private GKE, Artifact Registry, Agent Gateway,
│                                  # AuthzPolicies, IAM, audit logs, telemetry & Monitoring alerts
├── docs/
│   └── governance/
│       └── AGENT_GOVERNANCE.md    # Ownership, permissions, Memory Bank, reviews, evals & privacy
├── scripts/
│   ├── configure_memory_bank.py   # Applies Memory Bank customization config to Agent Runtime
│   └── run_memory_bank_eval.py    # Cross-session Memory Bank eval runner (ephemeral cleanup)
├── tests/
│   ├── unit/                      # Unit tests (tools, MCP auth, CIDR, Memory Bank, OTel metrics)
│   ├── integration/               # FastAPI, A2A & ADK integration tests
│   └── eval/                      # Response quality & Memory Bank eval datasets/configs
├── .env.example                   # Placeholder environment configuration
├── GEMINI.md                      # Coding agent workflow guide
├── LICENSE                        # Apache License 2.0
└── pyproject.toml                 # Dependencies and tooling configuration
```

---

## Quickstart (Local Development)

### 1. Prerequisites
- Python 3.12+, [`uv`](https://docs.astral.sh/uv/), and [`google-agents-cli`](https://pypi.org/project/google-agents-cli/)
- A Google Cloud project with Vertex AI enabled (or a Gemini API key for local testing)
- Optional: local `kubeconfig` for testing `app/tools.py` directly, or `MCP_SERVER_URL` pointing to `mcp_server/`

### 2. Install & Configure
```bash
uv tool install google-agents-cli
uv sync
cp .env.example .env
# Edit .env with your GCP project ID or GEMINI_API_KEY
```

### 3. Run Locally
```bash
# Interactive web playground
agents-cli playground

# Single CLI prompt
agents-cli run "Inspect the pods in the default namespace and report any failures"

# FastAPI server (ADK SSE + A2A endpoints)
uv run uvicorn app.fast_api_app:app --host 0.0.0.0 --port 8000 --reload
```

> **Optional ingress allowlisting**: Set `ALLOWED_CIDRS="10.0.0.0/8,..."` to enforce CIDR-based filtering in `app/fast_api_app.py`.

---

## Deploying to Google Cloud

1. **Configure local Terraform variables** (never commit `vars/local.tfvars`—it is gitignored):
   ```hcl
   # deployment/terraform/single-project/vars/local.tfvars
   project_name = "k8s-agent"
   project_id   = "<your-gcp-project-id>"
   region       = "us-east1"

   gke_authorized_networks = [
     {
       cidr_block   = "<your-public-ip>/32"
       display_name = "local-workstation"
     }
   ]

   # Set after deploying Agent Runtime with --agent-identity
   agent_spiffe_uri = "spiffe://agents.global.proj-<project-number>.system.id.goog/resources/aiplatform/projects/<project-number>/locations/<region>/reasoningEngines/<engine-id>"
   ```
2. **Provision infrastructure with Terraform** in `deployment/terraform/single-project/` (`network.tf`, `gke.tf`, `registry.tf`, `iam.tf`, `storage.tf`, `telemetry.tf`, `monitoring_alerts.tf`, `agent_gateway.tf`, `agent_gateway_policies.tf`).
3. **Build and deploy `mcp_server/`** to the private GKE cluster using `mcp_server/cloudbuild.yaml` and `deployment/k8s/mcp-server/` (substituting `${MCP_IMAGE_URI}`, `${MCP_EXPECTED_AUDIENCE}`, and `${SPIFFE_USER}`).
4. **Deploy Agent Runtime** with SPIFFE Agent Identity and Agent Gateway egress:
   ```bash
   agents-cli deploy \
     --project <your-gcp-project-id> \
     --region us-east1 \
     --agent-identity \
     --agent-gateway-egress projects/<your-gcp-project-id>/locations/us-east1/agentGateways/<gateway-name> \
     --update-env-vars "MCP_SERVER_URL=http://<mcp-lb-ip>,GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY=true,OTEL_SERVICE_NAME=k8s-agent,OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental"
   ```
5. **Configure Memory Bank topics**:
   ```bash
   uv run python scripts/configure_memory_bank.py \
     --project <your-gcp-project-id> \
     --location us-east1
   ```

---

## Testing, Linting & Evaluation

```bash
# Unit tests (40 tests: K8s tools, MCP STS auth & impersonation, CIDR, Memory Bank, OTel metrics)
uv run pytest tests/unit

# Integration tests
uv run pytest tests/integration

# Linter
uv run ruff check .

# Terraform validation
terraform -chdir=deployment/terraform/single-project validate

# Response quality evaluation
agents-cli eval run

# Cross-session Memory Bank recall evaluation (cleans up synthetic memories automatically)
uv run python scripts/run_memory_bank_eval.py \
  --project <your-gcp-project-id> \
  --location us-east1 \
  --output artifacts/memory_bank_traces/traces.json
agents-cli eval grade \
  --traces artifacts/memory_bank_traces/traces.json \
  --config tests/eval/memory_bank_eval_config.yaml
```

### Benchmark Results
Latest cross-session Memory Bank + live MCP evaluation (post-SPIFFE & impersonation cutover, 3 recurring incident scenarios: `OOMKilled`, `ImagePullBackOff`, `DiskPressure`):

| Metric | Score | Notes |
| :--- | :---: | :--- |
| `memory_fact_recall` | **`1.0000`** | `6/6`, `6/6`, and `5/5` expected facts recalled across brand-new sessions |
| `memory_recall_quality` | **`5.0000 / 5`** | Clearly separated historical memory from live cluster state |
| `live_cluster_check` | **`1.0000`** | Live GKE MCP tool calls executed in all 3 cases |

---

## Observability & Governance

- **Distributed Tracing**: `invoke_workflow` → `invoke_agent` → `call_llm` → `generate_content` → `execute_tool` spans in Cloud Trace (`service.name="k8s-agent"`).
- **Per-Investigation Metrics**: `k8s_agent.investigation.tokens`, `k8s_agent.investigation.tool_calls`, and `k8s_agent.investigation.duration_s` histograms recorded at the end of every run via OpenTelemetry callbacks (`app/app_utils/investigation_metrics.py`).
- **Budget Alerting**: Cloud Monitoring alert policy fires when p95 tokens exceed `50,000` or p95 duration exceeds `60s` (`deployment/terraform/single-project/monitoring_alerts.tf`).
- **Structured Telemetry**: `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=NO_CONTENT` and `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false` keep raw prompt/response text out of spans; optional JSONL completion uploads land in a bucket-scoped GCS bucket joined with BigQuery (`<project_name>_telemetry.completions_view`).
- **Governance Policy**: Full ownership, Gateway permissions, Memory Bank boundaries, review gates, eval pass bars, and telemetry RBAC matrix are documented in [`docs/governance/AGENT_GOVERNANCE.md`](docs/governance/AGENT_GOVERNANCE.md).

---

## Sample Incident Report Output

Every investigation returns a structured, GitHub-flavored Markdown report containing:
1. **Incident Overview** (resource, namespace, severity badge, status phase, active image, diagnostic signature)
2. **Executive Summary & Impact**
3. **Root Cause Analysis (RCA)** (category, confidence level, technical diagnosis, possible causes)
4. **Supporting Evidence Table** (verbatim events and logs with diagnostic significance)
5. **Rollout & Version History** (ReplicaSet revision tracking and image diffs)
6. **Remediation Plan** (copy-pasteable fix, verification commands, and prevention guidance)

---

## Security & Public-Repo Hygiene

- No project IDs, project numbers, engine IDs, public IPs, personal emails, or secrets are committed anywhere in this repository.
- Local state and credentials (`*.tfstate*`, `*local.tfvars`, `deployment_metadata.json`, `.env`, `artifacts/`, `*.pem`, `*-key.json`) are excluded via [`.gitignore`](.gitignore).

## License

Licensed under the [Apache License 2.0](LICENSE).
