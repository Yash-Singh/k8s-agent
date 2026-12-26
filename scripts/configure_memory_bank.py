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

"""Apply the k8s-agent Memory Bank customization config to an Agent Runtime instance."""

from __future__ import annotations

import argparse
import json
import pathlib

import agentplatform
from agentplatform._genai.types import ReasoningEngineContextSpec

from app.app_utils.memory_config import memory_bank_config


def _resolve_resource_name(explicit_name: str | None) -> str:
    if explicit_name:
        return explicit_name
    metadata_path = pathlib.Path(__file__).resolve().parent.parent / "deployment_metadata.json"
    if metadata_path.is_file():
        metadata = json.loads(metadata_path.read_text())
        if resource_name := metadata.get("remote_agent_runtime_id"):
            return resource_name
    raise SystemExit(
        "No Agent Runtime resource name provided. Pass --engine-name or populate deployment_metadata.json."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="GCP project ID")
    parser.add_argument("--location", default="us-east1", help="GCP region")
    parser.add_argument(
        "--engine-name",
        default=None,
        help="Full Reasoning Engine resource name (defaults to deployment_metadata.json)",
    )
    args = parser.parse_args()

    resource_name = _resolve_resource_name(args.engine_name)
    client = agentplatform.Client(project=args.project, location=args.location)

    print(f"Updating Memory Bank context_spec on: {resource_name}")
    client.agent_engines.update(
        name=resource_name,
        config={
            "context_spec": ReasoningEngineContextSpec(
                memory_bank_config=memory_bank_config,
            ),
        },
    )
    print("Memory Bank configuration updated successfully.")


if __name__ == "__main__":
    main()
