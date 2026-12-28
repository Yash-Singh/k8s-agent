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

"""OpenTelemetry per-investigation run metrics for k8s-agent.

Tracks total tokens, tool calls, and end-to-end duration per ADK invocation
using callbacks, and records three OpenTelemetry histograms once at the end of
every run without replacing ADK's global MeterProvider (so Agent Runtime's
request-driven OTLP exporter flushes them to Cloud Monitoring automatically).
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from opentelemetry import metrics

logger = logging.getLogger(__name__)

METER_NAME = "k8s_agent.investigation"
TOKENS_METRIC_NAME = "k8s_agent.investigation.tokens"
TOOL_CALLS_METRIC_NAME = "k8s_agent.investigation.tool_calls"
DURATION_METRIC_NAME = "k8s_agent.investigation.duration_s"


@dataclass
class _RunStats:
    start_time: float
    total_tokens: int = 0
    tool_calls: int = 0


_lock = threading.Lock()
_run_stats: dict[str, _RunStats] = {}
_instruments_lock = threading.Lock()
_instruments_provider_id: int | None = None
_tokens_hist: Any = None
_tool_calls_hist: Any = None
_duration_hist: Any = None


def _get_instruments() -> tuple[Any, Any, Any]:
    """Lazily create histograms from the active global MeterProvider."""
    global _instruments_provider_id, _tokens_hist, _tool_calls_hist, _duration_hist
    provider = metrics.get_meter_provider()
    provider_id = id(provider)
    if _instruments_provider_id == provider_id and _tokens_hist is not None:
        return _tokens_hist, _tool_calls_hist, _duration_hist

    with _instruments_lock:
        if _instruments_provider_id == provider_id and _tokens_hist is not None:
            return _tokens_hist, _tool_calls_hist, _duration_hist

        meter = provider.get_meter(METER_NAME)
        _tokens_hist = meter.create_histogram(
            name=TOKENS_METRIC_NAME,
            unit="{token}",
            description="Total tokens consumed per Kubernetes investigation run.",
        )
        _tool_calls_hist = meter.create_histogram(
            name=TOOL_CALLS_METRIC_NAME,
            unit="{call}",
            description="Number of tool calls executed per Kubernetes investigation run.",
        )
        _duration_hist = meter.create_histogram(
            name=DURATION_METRIC_NAME,
            unit="s",
            description="End-to-end duration of a Kubernetes investigation run in seconds.",
        )
        _instruments_provider_id = provider_id
        return _tokens_hist, _tool_calls_hist, _duration_hist


def _extract_token_count(llm_response: Any) -> int:
    """Extract total token count from an ADK LlmResponse usage_metadata object."""
    usage = getattr(llm_response, "usage_metadata", None)
    if usage is None:
        return 0
    total = getattr(usage, "total_token_count", None)
    if isinstance(total, int) and total >= 0:
        return total
    prompt = getattr(usage, "prompt_token_count", None) or 0
    candidates = getattr(usage, "candidates_token_count", None) or 0
    return int(prompt) + int(candidates)


def before_investigation_callback(callback_context: Any) -> None:
    """Initialize per-invocation counters at the start of an investigation run."""
    inv_id = str(getattr(callback_context, "invocation_id", "") or "")
    if not inv_id:
        return
    with _lock:
        _run_stats[inv_id] = _RunStats(start_time=time.monotonic())


def after_model_metrics_callback(
    callback_context: Any,
    llm_response: Any,
) -> None:
    """Accumulate token usage from each LLM call within the investigation run."""
    inv_id = str(getattr(callback_context, "invocation_id", "") or "")
    if not inv_id:
        return
    tokens = _extract_token_count(llm_response)
    with _lock:
        stats = _run_stats.get(inv_id)
        if stats is None:
            stats = _RunStats(start_time=time.monotonic())
            _run_stats[inv_id] = stats
        stats.total_tokens += tokens


def after_tool_metrics_callback(
    tool: Any,
    args: dict[str, Any],
    tool_context: Any,
    tool_response: Any,
) -> None:
    """Increment the tool-call counter for the active investigation run."""
    del tool, args, tool_response
    inv_id = str(getattr(tool_context, "invocation_id", "") or "")
    if not inv_id:
        return
    with _lock:
        stats = _run_stats.get(inv_id)
        if stats is None:
            stats = _RunStats(start_time=time.monotonic())
            _run_stats[inv_id] = stats
        stats.tool_calls += 1


def record_investigation_metrics_callback(callback_context: Any) -> None:
    """Emit tokens, tool calls, and duration histograms once at the end of a run."""
    inv_id = str(getattr(callback_context, "invocation_id", "") or "")
    agent_name = str(getattr(callback_context, "agent_name", "k8s_agent"))
    with _lock:
        stats = _run_stats.pop(inv_id, None) if inv_id else None

    if stats is None:
        return

    duration_s = round(max(0.0, time.monotonic() - stats.start_time), 4)
    attrs = {"agent.name": agent_name}
    tokens_hist, tool_calls_hist, duration_hist = _get_instruments()
    tokens_hist.record(stats.total_tokens, attrs)
    tool_calls_hist.record(stats.tool_calls, attrs)
    duration_hist.record(duration_s, attrs)

    logger.info(
        "Investigation run metrics recorded: tokens=%d tool_calls=%d duration_s=%.4f",
        stats.total_tokens,
        stats.tool_calls,
        duration_s,
        extra={
            "investigation_invocation_id": inv_id,
            "investigation_tokens": stats.total_tokens,
            "investigation_tool_calls": stats.tool_calls,
            "investigation_duration_s": duration_s,
            "agent_name": agent_name,
        },
    )
