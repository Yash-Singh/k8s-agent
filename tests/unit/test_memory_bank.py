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

"""Unit tests for Agent Platform Memory Bank configuration and agent wiring."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from google.adk.memory.in_memory_memory_service import InMemoryMemoryService
from google.adk.memory.vertex_ai_memory_bank_service import VertexAiMemoryBankService
from google.adk.tools.preload_memory_tool import PreloadMemoryTool

from app.agent import generate_memories_callback, root_agent
from app.app_utils import services
from app.app_utils.memory_config import memory_bank_config


def test_agent_has_memory_wired() -> None:
    assert any(isinstance(tool, PreloadMemoryTool) for tool in root_agent.tools)
    callbacks = root_agent.after_agent_callback
    if isinstance(callbacks, list):
        assert generate_memories_callback in callbacks
    else:
        assert callbacks is generate_memories_callback


def test_memory_bank_config_topics() -> None:
    assert memory_bank_config.customization_configs
    topics = memory_bank_config.customization_configs[0].memory_topics
    custom_labels = {
        t.custom_memory_topic.label for t in topics if t.custom_memory_topic
    }
    managed_enums = {
        t.managed_memory_topic.managed_topic_enum.name
        for t in topics
        if t.managed_memory_topic and t.managed_memory_topic.managed_topic_enum
    }
    assert custom_labels == {
        "kubernetes_incidents",
        "remediations_and_resolutions",
        "cluster_topology_and_patterns",
    }
    assert managed_enums == {"KEY_CONVERSATION_DETAILS", "EXPLICIT_INSTRUCTIONS"}


def test_memory_service_local_default(monkeypatch: pytest.MonkeyPatch) -> None:
    services.get_memory_service.cache_clear()
    monkeypatch.delenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", raising=False)
    try:
        assert isinstance(services.get_memory_service(), InMemoryMemoryService)
    finally:
        services.get_memory_service.cache_clear()


def test_memory_service_agent_runtime_location_precedence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    services.get_memory_service.cache_clear()
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "demo-project")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "global")
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION", "us-east1")
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "1234567890")
    try:
        svc = services.get_memory_service()
        assert isinstance(svc, VertexAiMemoryBankService)
        assert svc._project == "demo-project"
        assert svc._location == "us-east1"
        assert svc._agent_engine_id == "1234567890"
    finally:
        services.get_memory_service.cache_clear()


def test_generate_memories_callback_calls_add_session() -> None:
    ctx = AsyncMock()
    asyncio.run(generate_memories_callback(ctx))
    ctx.add_session_to_memory.assert_awaited_once()


def test_generate_memories_callback_handles_missing_service() -> None:
    ctx = AsyncMock()
    ctx.add_session_to_memory.side_effect = ValueError("Memory service unavailable")
    asyncio.run(generate_memories_callback(ctx))
    ctx.add_session_to_memory.assert_awaited_once()
