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

from types import SimpleNamespace

from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from app.app_utils import investigation_metrics as im


def _collect_histograms(reader: InMemoryMetricReader) -> dict[str, dict]:
    data = reader.get_metrics_data()
    assert data is not None
    result: dict[str, dict] = {}
    for rm in data.resource_metrics:
        for sm in rm.scope_metrics:
            for metric in sm.metrics:
                pt = metric.data.data_points[0]
                result[metric.name] = {
                    "count": pt.count,
                    "sum": pt.sum,
                    "attributes": dict(pt.attributes),
                }
    return result


def test_records_tokens_tool_calls_and_duration_once_per_run(monkeypatch) -> None:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    monkeypatch.setattr(metrics, "get_meter_provider", lambda: provider)
    monkeypatch.setattr(im, "_instruments_provider_id", None)
    monkeypatch.setattr(im, "_tokens_hist", None)

    ticks = iter([100.0, 104.25])
    monkeypatch.setattr(im.time, "monotonic", lambda: next(ticks))

    ctx = SimpleNamespace(invocation_id="inv-1", agent_name="k8s_agent")
    im.before_investigation_callback(ctx)
    im.after_model_metrics_callback(
        ctx,
        SimpleNamespace(
            usage_metadata=SimpleNamespace(
                total_token_count=1200,
                prompt_token_count=900,
                candidates_token_count=300,
            )
        ),
    )
    im.after_tool_metrics_callback(object(), {}, ctx, "ok")
    im.after_tool_metrics_callback(object(), {}, ctx, "ok")
    # Fallback when total_token_count is missing
    im.after_model_metrics_callback(
        ctx,
        SimpleNamespace(
            usage_metadata=SimpleNamespace(
                total_token_count=None,
                prompt_token_count=500,
                candidates_token_count=250,
            )
        ),
    )
    im.record_investigation_metrics_callback(ctx)

    recorded = _collect_histograms(reader)
    assert recorded[im.TOKENS_METRIC_NAME] == {
        "count": 1,
        "sum": 1950,
        "attributes": {"agent.name": "k8s_agent"},
    }
    assert recorded[im.TOOL_CALLS_METRIC_NAME] == {
        "count": 1,
        "sum": 2,
        "attributes": {"agent.name": "k8s_agent"},
    }
    assert recorded[im.DURATION_METRIC_NAME]["count"] == 1
    assert recorded[im.DURATION_METRIC_NAME]["sum"] == 4.25
    assert recorded[im.DURATION_METRIC_NAME]["attributes"] == {
        "agent.name": "k8s_agent"
    }
    # Second call with same invocation_id is a no-op (state popped cleanly)
    im.record_investigation_metrics_callback(ctx)
    assert im._run_stats.get("inv-1") is None


def test_agent_wires_investigation_metrics_callbacks() -> None:
    from app.agent import generate_memories_callback, root_agent

    assert root_agent.before_agent_callback is im.before_investigation_callback
    assert root_agent.after_model_callback is im.after_model_metrics_callback
    assert root_agent.after_tool_callback is im.after_tool_metrics_callback
    assert root_agent.after_agent_callback == [
        im.record_investigation_metrics_callback,
        generate_memories_callback,
    ]
