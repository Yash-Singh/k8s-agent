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

"""Streamable HTTP MCP server exposing read-only Kubernetes investigation tools.

Runs inside the target GKE cluster using in-cluster RBAC (k8s-agent-reader) so
the agent running on Vertex AI Agent Runtime can remotely inspect and
troubleshoot the cluster over authenticated HTTP (/mcp).
"""

from __future__ import annotations

import hmac
import os

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.tools import (
    check_kubernetes_deployments,
    get_deployment_history,
    get_nodes_info,
    get_pod_events,
    get_pod_logs,
    inspect_kubernetes_pods,
)


def create_mcp_server() -> FastMCP:
    """Create a fresh FastMCP server registered with all read-only SRE tools."""
    server = FastMCP(
        name="k8s-agent-mcp",
        instructions=(
            "Read-only Kubernetes cluster investigation and SRE troubleshooting tools."
        ),
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8080")),
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        # Behind a GKE LoadBalancer IP, Host headers are the LB IP/domain rather
        # than localhost; authentication is enforced by BearerAuthMiddleware below.
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False,
        ),
    )

    for tool_fn in (
        inspect_kubernetes_pods,
        check_kubernetes_deployments,
        get_nodes_info,
        get_pod_logs,
        get_pod_events,
        get_deployment_history,
    ):
        server.add_tool(tool_fn)

    return server


class BearerAuthMiddleware(BaseHTTPMiddleware):
    """Require a valid Bearer token matching MCP_API_KEY on all non-health routes."""

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.url.path == "/healthz":
            return await call_next(request)

        allow_unauth = os.getenv("MCP_ALLOW_UNAUTHENTICATED", "").lower() in (
            "true",
            "1",
        )
        expected_token = os.getenv("MCP_API_KEY", "").strip()

        if not expected_token:
            if allow_unauth:
                return await call_next(request)
            return JSONResponse(
                status_code=503,
                content={"error": "MCP_API_KEY is not configured"},
            )

        auth_header = request.headers.get("authorization", "")
        scheme, _, provided_token = auth_header.partition(" ")
        if scheme.lower() != "bearer" or not provided_token:
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized: missing Bearer token"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        if not hmac.compare_digest(provided_token.strip(), expected_token):
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized: invalid Bearer token"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        return await call_next(request)


async def healthz(_request: Request) -> JSONResponse:
    """Unauthenticated liveness/readiness endpoint for GKE probes."""
    return JSONResponse({"status": "ok"})


def create_app():
    """Build the Starlette ASGI app preserving FastMCP's streamable HTTP lifespan."""
    starlette_app = create_mcp_server().streamable_http_app()
    starlette_app.add_route("/healthz", healthz, methods=["GET"])
    starlette_app.add_middleware(BearerAuthMiddleware)
    return starlette_app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
