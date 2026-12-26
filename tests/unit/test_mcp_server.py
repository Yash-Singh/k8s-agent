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

"""Unit tests for the remote Kubernetes MCP server and agent MCP wiring."""

import pytest
from starlette.testclient import TestClient

from app.agent import _build_tools, _mcp_headers
from mcp_server.server import create_app

EXPECTED_TOOLS = {
    "inspect_kubernetes_pods",
    "check_kubernetes_deployments",
    "get_nodes_info",
    "get_pod_logs",
    "get_pod_events",
    "get_deployment_history",
}


def _mcp_headers_dict(token: str | None = None) -> dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def test_healthz_unauthenticated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_API_KEY", "test-secret-token")
    with TestClient(create_app()) as client:
        resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_mcp_fails_closed_without_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_API_KEY", raising=False)
    monkeypatch.delenv("MCP_ALLOW_UNAUTHENTICATED", raising=False)
    with TestClient(create_app()) as client:
        resp = client.post(
            "/mcp",
            headers=_mcp_headers_dict(),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
    assert resp.status_code == 503


def test_mcp_rejects_missing_or_invalid_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_API_KEY", "test-secret-token")
    with TestClient(create_app()) as client:
        missing = client.post(
            "/mcp",
            headers=_mcp_headers_dict(),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        invalid = client.post(
            "/mcp",
            headers=_mcp_headers_dict("wrong-token"),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
    assert missing.status_code == 401
    assert invalid.status_code == 401


def test_mcp_lists_all_six_k8s_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_API_KEY", "test-secret-token")
    with TestClient(create_app()) as client:
        init_resp = client.post(
            "/mcp",
            headers=_mcp_headers_dict("test-secret-token"),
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
            headers=_mcp_headers_dict("test-secret-token"),
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        assert list_resp.status_code == 200
        tools = {t["name"] for t in list_resp.json()["result"]["tools"]}
        assert tools == EXPECTED_TOOLS


def test_agent_tools_fallback_to_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_SERVER_URL", raising=False)
    tools = _build_tools()
    assert len(tools) == 6
    assert {fn.__name__ for fn in tools} == EXPECTED_TOOLS


def test_agent_tools_use_mcp_when_url_set(monkeypatch: pytest.MonkeyPatch) -> None:
    from google.adk.tools.mcp_tool import McpToolset

    monkeypatch.setenv("MCP_SERVER_URL", "http://example-mcp.local")
    monkeypatch.setenv("MCP_API_KEY", "abc123")
    tools = _build_tools()
    assert len(tools) == 1
    assert isinstance(tools[0], McpToolset)
    assert tools[0]._connection_params.url == "http://example-mcp.local/mcp"
    assert _mcp_headers(None) == {"Authorization": "Bearer abc123"}
