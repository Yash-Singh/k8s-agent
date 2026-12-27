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

Runs inside the target GKE cluster and verifies each caller's Google Cloud STS
OIDC ID token asserting its SPIFFE Agent Identity. Once verified against
ALLOWED_SPIFFE_IDS, the server forwards that identity to the Kubernetes API
server via Impersonate-User so RBAC and audit logs enforce per-agent access.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any

import jwt
from jwt import PyJWKClient
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.tools import (
    IMPERSONATE_USER_VAR,
    check_kubernetes_deployments,
    get_deployment_history,
    get_nodes_info,
    get_pod_events,
    get_pod_logs,
    inspect_kubernetes_pods,
)

logger = logging.getLogger(__name__)

_SPIFFE_RESOURCE_RE = re.compile(
    r"^(agents\.global\.[^/]+\.system\.id\.goog)/resources/aiplatform/"
    r"projects/([^/]+)/locations/[^/]+/reasoningEngines/[^/]+$"
)
_JWK_CLIENTS: dict[str, PyJWKClient] = {}


def _normalize_identity(identity: str) -> str:
    """Strip whitespace and optional principal:// or spiffe:// URI scheme."""
    value = identity.strip()
    for prefix in ("principal://", "spiffe://"):
        if value.startswith(prefix):
            return value[len(prefix) :]
    return value


def _extract_spiffe_user(claims: dict[str, Any]) -> str:
    """Extract and canonicalize the caller identity from verified OIDC claims."""
    sub = str(claims.get("sub") or "").strip()
    email = str(claims.get("email") or "").strip()
    if sub.startswith(("spiffe://", "principal://")) or "agents.global." in sub:
        raw = sub
    elif email:
        raw = email
    else:
        raw = sub

    canonical = _normalize_identity(raw)
    if canonical.startswith("agents.global."):
        return f"spiffe://{canonical}"
    return canonical


def _get_allowed_identities() -> set[str]:
    """Parse normalized allowlisted SPIFFE identities from ALLOWED_SPIFFE_IDS."""
    raw = os.getenv("ALLOWED_SPIFFE_IDS", "").strip()
    if not raw:
        return set()
    return {_normalize_identity(entry) for entry in raw.split(",") if entry.strip()}


def _derive_expected_issuers(allowed_identities: set[str]) -> set[str]:
    """Derive trusted STS OIDC issuers from MCP_ALLOWED_ISSUERS or ALLOWED_SPIFFE_IDS."""
    explicit = os.getenv("MCP_ALLOWED_ISSUERS", "").strip()
    if explicit:
        return {entry.strip().rstrip("/") for entry in explicit.split(",") if entry.strip()}

    issuers: set[str] = set()
    for identity in allowed_identities:
        match = _SPIFFE_RESOURCE_RE.match(identity)
        if match:
            pool, project_number = match.groups()
            issuers.add(
                f"https://sts.googleapis.com/v1/projects/{project_number}"
                f"/locations/global/workloadIdentityPools/{pool}"
            )
    return issuers


def _get_jwk_client(issuer: str) -> PyJWKClient:
    """Return a cached PyJWKClient for a trusted STS issuer."""
    client = _JWK_CLIENTS.get(issuer)
    if client is None:
        client = PyJWKClient(f"{issuer}/openid/jwks", cache_jwk_set=True, lifespan=3600)
        _JWK_CLIENTS[issuer] = client
    return client


def _verify_spiffe_id_token(
    token: str,
    audience: str,
    allowed_issuers: set[str],
) -> dict[str, Any]:
    """Verify an RS256 OIDC ID token issued by an allowlisted Google Cloud STS pool."""
    unverified_iss = str(
        jwt.decode(token, options={"verify_signature": False}).get("iss") or ""
    ).rstrip("/")
    # Check against the allowlisted issuer set BEFORE fetching any JWKS URL.
    if unverified_iss not in allowed_issuers:
        raise ValueError(f"Untrusted token issuer: {unverified_iss!r}")

    signing_key = _get_jwk_client(unverified_iss).get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        audience=audience,
        issuer=unverified_iss,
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
        # than localhost; authentication is enforced by SpiffeAuthMiddleware below.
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


class SpiffeAuthMiddleware(BaseHTTPMiddleware):
    """Verify SPIFFE OIDC tokens and bind Kubernetes user impersonation per request."""

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.url.path == "/healthz":
            return await call_next(request)

        expected_audience = os.getenv("MCP_EXPECTED_AUDIENCE", "").strip()
        allowed_identities = _get_allowed_identities()
        allowed_issuers = _derive_expected_issuers(allowed_identities)
        if not expected_audience or not allowed_identities or not allowed_issuers:
            return JSONResponse(
                status_code=503,
                content={
                    "error": (
                        "Server auth misconfigured: MCP_EXPECTED_AUDIENCE and "
                        "ALLOWED_SPIFFE_IDS (or MCP_ALLOWED_ISSUERS) must be set"
                    )
                },
            )

        auth_header = request.headers.get("authorization", "")
        scheme, _, token = auth_header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized: missing Bearer OIDC token"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        try:
            claims = _verify_spiffe_id_token(
                token.strip(), expected_audience, allowed_issuers
            )
        except (ValueError, jwt.PyJWTError) as exc:
            logger.warning("OIDC verification failed (%s: %s)", type(exc).__name__, exc)
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized: invalid or expired OIDC token"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        impersonated_user = _extract_spiffe_user(claims)
        if _normalize_identity(impersonated_user) not in allowed_identities:
            return JSONResponse(
                status_code=403,
                content={
                    "error": "Forbidden: caller identity is not in ALLOWED_SPIFFE_IDS"
                },
            )

        reset_token = IMPERSONATE_USER_VAR.set(impersonated_user)
        try:
            return await call_next(request)
        finally:
            IMPERSONATE_USER_VAR.reset(reset_token)


async def healthz(_request: Request) -> JSONResponse:
    """Unauthenticated liveness/readiness endpoint for GKE probes."""
    return JSONResponse({"status": "ok"})


def create_app():
    """Build the Starlette ASGI app preserving FastMCP's streamable HTTP lifespan."""
    starlette_app = create_mcp_server().streamable_http_app()
    starlette_app.add_route("/healthz", healthz, methods=["GET"])
    starlette_app.add_middleware(SpiffeAuthMiddleware)
    return starlette_app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
