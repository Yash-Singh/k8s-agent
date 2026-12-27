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

"""Unit tests for the SPIFFE-authenticated Kubernetes MCP server and agent wiring."""

from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from app.agent import _build_tools, _mcp_headers
from app.tools import IMPERSONATE_USER_VAR, _get_k8s_apis
from mcp_server.server import create_app

EXPECTED_TOOLS = {
    "inspect_kubernetes_pods",
    "check_kubernetes_deployments",
    "get_nodes_info",
    "get_pod_logs",
    "get_pod_events",
    "get_deployment_history",
}

TEST_AUDIENCE = "http://example-mcp.local"
TEST_SPIFFE_PRINCIPAL = (
    "agents.global.proj-123456.system.id.goog/resources/aiplatform/"
    "projects/123456/locations/us-east1/reasoningEngines/987654"
)
TEST_SPIFFE_URI = f"spiffe://{TEST_SPIFFE_PRINCIPAL}"


def _mcp_request_headers(token: str | None = None) -> dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _configure_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_EXPECTED_AUDIENCE", TEST_AUDIENCE)
    monkeypatch.setenv("ALLOWED_SPIFFE_IDS", f"principal://{TEST_SPIFFE_PRINCIPAL}")


def test_healthz_unauthenticated(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure_auth_env(monkeypatch)
    with TestClient(create_app()) as client:
        resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_mcp_fails_closed_without_auth_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_EXPECTED_AUDIENCE", raising=False)
    monkeypatch.delenv("ALLOWED_SPIFFE_IDS", raising=False)
    with TestClient(create_app()) as client:
        resp = client.post(
            "/mcp",
            headers=_mcp_request_headers("any-token"),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
    assert resp.status_code == 503


def test_mcp_rejects_missing_or_invalid_token(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure_auth_env(monkeypatch)
    monkeypatch.setattr(
        "mcp_server.server._verify_spiffe_id_token",
        MagicMock(side_effect=ValueError("invalid token")),
    )
    with TestClient(create_app()) as client:
        missing = client.post(
            "/mcp",
            headers=_mcp_request_headers(),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        invalid = client.post(
            "/mcp",
            headers=_mcp_request_headers("bad-jwt"),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
    assert missing.status_code == 401
    assert invalid.status_code == 401


def test_mcp_rejects_unlisted_spiffe_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure_auth_env(monkeypatch)
    monkeypatch.setattr(
        "mcp_server.server._verify_spiffe_id_token",
        lambda token, aud, issuers: {
            "sub": "spiffe://agents.global.proj-other.system.id.goog/resources/aiplatform/projects/0/locations/us-east1/reasoningEngines/1",
            "aud": aud,
        },
    )
    with TestClient(create_app()) as client:
        resp = client.post(
            "/mcp",
            headers=_mcp_request_headers("valid-other-jwt"),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
    assert resp.status_code == 403


def test_mcp_lists_tools_and_sets_impersonation_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_auth_env(monkeypatch)
    verified_calls: list[tuple[str, str]] = []
    observed_impersonation: list[str | None] = []

    def fake_verify(token: str, aud: str, issuers: set[str]) -> dict[str, str]:
        expected_iss = (
            "https://sts.googleapis.com/v1/projects/123456/locations/global/"
            "workloadIdentityPools/agents.global.proj-123456.system.id.goog"
        )
        assert issuers == {expected_iss}
        verified_calls.append((token, aud))
        return {"sub": TEST_SPIFFE_URI, "aud": aud}

    def get_nodes_info(node_name: str = "") -> str:
        observed_impersonation.append(IMPERSONATE_USER_VAR.get())
        return "node-1 Ready"

    monkeypatch.setattr("mcp_server.server._verify_spiffe_id_token", fake_verify)
    monkeypatch.setattr("mcp_server.server.get_nodes_info", get_nodes_info)

    with TestClient(create_app()) as client:
        init_resp = client.post(
            "/mcp",
            headers=_mcp_request_headers("valid-spiffe-jwt"),
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1.0"},
                },
            },
        )
        assert init_resp.status_code == 200

        list_resp = client.post(
            "/mcp",
            headers=_mcp_request_headers("valid-spiffe-jwt"),
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        assert list_resp.status_code == 200
        tools = {t["name"] for t in list_resp.json()["result"]["tools"]}
        assert tools == EXPECTED_TOOLS

        call_resp = client.post(
            "/mcp",
            headers=_mcp_request_headers("valid-spiffe-jwt"),
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "get_nodes_info", "arguments": {}},
            },
        )
        assert call_resp.status_code == 200
        assert observed_impersonation == [TEST_SPIFFE_URI]
        assert IMPERSONATE_USER_VAR.get() is None
        assert verified_calls[0] == ("valid-spiffe-jwt", TEST_AUDIENCE)


def test_get_k8s_apis_sets_impersonate_user_header() -> None:
    token = IMPERSONATE_USER_VAR.set(TEST_SPIFFE_URI)
    try:
        with (
            patch("app.tools.config.load_incluster_config"),
            patch("app.tools.client.ApiClient") as mock_api_client_cls,
            patch("app.tools.client.CoreV1Api"),
            patch("app.tools.client.AppsV1Api"),
        ):
            _get_k8s_apis()
            mock_api_client_cls.return_value.set_default_header.assert_called_once_with(
                "Impersonate-User", TEST_SPIFFE_URI
            )
    finally:
        IMPERSONATE_USER_VAR.reset(token)


def test_agent_tools_fallback_to_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_SERVER_URL", raising=False)
    tools = _build_tools()
    assert len(tools) == 6
    assert {fn.__name__ for fn in tools} == EXPECTED_TOOLS


def test_agent_tools_use_mcp_when_url_set(monkeypatch: pytest.MonkeyPatch) -> None:
    from google.adk.tools.mcp_tool import McpToolset

    calls: list[str] = []

    def fake_fetch_id_token(audience: str) -> str:
        calls.append(audience)
        return f"spiffe-jwt-{len(calls)}"

    monkeypatch.setenv("MCP_SERVER_URL", "http://example-mcp.local")
    monkeypatch.delenv("MCP_AUTH_AUDIENCE", raising=False)
    monkeypatch.setattr("app.agent._fetch_spiffe_id_token", fake_fetch_id_token)

    tools = _build_tools()
    assert len(tools) == 1
    assert isinstance(tools[0], McpToolset)
    assert tools[0]._connection_params.url == "http://example-mcp.local/mcp"
    assert _mcp_headers(None) == {"Authorization": "Bearer spiffe-jwt-1"}
    assert _mcp_headers(None) == {"Authorization": "Bearer spiffe-jwt-2"}
    assert calls == ["http://example-mcp.local", "http://example-mcp.local"]


def test_mcp_headers_respect_explicit_audience(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[str] = []

    monkeypatch.setenv("MCP_SERVER_URL", "http://example-mcp.local/mcp")
    monkeypatch.setenv("MCP_AUTH_AUDIENCE", "https://custom-mcp.example.com")
    monkeypatch.setattr(
        "app.agent._fetch_spiffe_id_token",
        lambda aud: (captured.append(aud) or "custom-aud-jwt"),
    )

    assert _mcp_headers(None) == {"Authorization": "Bearer custom-aud-jwt"}
    assert captured == ["https://custom-mcp.example.com"]
