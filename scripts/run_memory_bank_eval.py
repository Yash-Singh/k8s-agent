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

"""Run cross-session Memory Bank eval against a deployed Agent Runtime engine.

For each case in tests/eval/datasets/memory-bank-dataset.json:
  1. Seeds Session 1 with a past resolved Kubernetes incident under an isolated user_id.
  2. Polls Agent Platform Memory Bank until the incident is consolidated.
  3. Opens a brand-new Session 2 and asks a troubleshooting question about the recurring issue.
  4. Saves canonical EvaluationDataset traces (ready for `agents-cli eval grade`).
  5. Deletes all synthetic memories created for the isolated eval user_id.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import uuid

import agentplatform


def _resolve_engine_name(explicit_name: str | None) -> str:
    if explicit_name:
        return explicit_name
    metadata_path = (
        pathlib.Path(__file__).resolve().parent.parent / "deployment_metadata.json"
    )
    if metadata_path.is_file():
        metadata = json.loads(metadata_path.read_text())
        if resource_name := metadata.get("remote_agent_runtime_id"):
            return resource_name
    raise SystemExit(
        "No Agent Runtime resource name provided. Pass --engine-name or populate deployment_metadata.json."
    )


def _extract_events(events: list[dict]) -> tuple[str, list[dict]]:
    text_chunks: list[str] = []
    trace_events: list[dict] = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        content = ev.get("content") or {}
        parts = content.get("parts") or []
        if parts:
            trace_events.append(
                {
                    "author": ev.get("author") or "k8s_agent",
                    "content": {"role": content.get("role", "model"), "parts": parts},
                }
            )
            for p in parts:
                if isinstance(p, dict) and p.get("text"):
                    text_chunks.append(p["text"])
    return "\n".join(text_chunks).strip(), trace_events


async def _run_single_turn(agent, *, user_id: str, message: str) -> tuple[str, list[dict]]:
    events: list[dict] = []
    async for ev in agent.async_stream_query(message=message, user_id=user_id):
        events.append(ev)
    return _extract_events(events)


async def _wait_for_new_memory(
    client: agentplatform.Client,
    *,
    engine_name: str,
    user_id: str,
    previous_count: int,
    timeout_s: int = 90,
) -> list[str]:
    elapsed = 0
    interval = 10
    while elapsed < timeout_s:
        await asyncio.sleep(interval)
        elapsed += interval
        mems = list(
            client.agent_engines.memories.list(
                name=engine_name,
                config={"filter": f'scope.user_id="{user_id}"'},
            )
        )
        print(f"    [poll {elapsed}s] memories stored for {user_id}: {len(mems)}")
        if len(mems) > previous_count:
            return [getattr(m, "fact", str(m)) for m in mems]
    return []


async def main_async(args: argparse.Namespace) -> None:
    engine_name = _resolve_engine_name(args.engine_name)
    dataset_path = pathlib.Path(args.dataset)
    output_path = pathlib.Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    raw = json.loads(dataset_path.read_text())
    cases = raw["eval_cases"]
    client = agentplatform.Client(project=args.project, location=args.location)
    agent = client.agent_engines.get(name=engine_name)

    graded_cases: list[dict] = []
    created_user_ids: list[str] = []

    try:
        for case in cases:
            case_id = case["eval_case_id"]
            user_id = f"eval-mb-{case_id[:16]}-{uuid.uuid4().hex[:6]}"
            created_user_ids.append(user_id)
            print(f"\n=== Case: {case_id} (user_id={user_id}) ===")

            # Session 1: seed past resolved incident
            print("  [Session 1] Seeding past incident...")
            await _run_single_turn(agent, user_id=user_id, message=case["seed_prompt"])

            # Wait for async Memory Bank consolidation
            print("  [Memory Bank] Waiting for consolidation...")
            facts = await _wait_for_new_memory(
                client,
                engine_name=engine_name,
                user_id=user_id,
                previous_count=0,
            )
            print(f"  [Memory Bank] Consolidated {len(facts)} memory(ies).")

            # Session 2: brand-new session asks about the recurring incident
            probe_text = case["prompt"]["parts"][0]["text"]
            print("  [Session 2] Querying recurring incident in new session...")
            final_text, model_events = await _run_single_turn(
                agent, user_id=user_id, message=probe_text
            )

            graded_cases.append(
                {
                    "eval_case_id": case_id,
                    "prompt": case["prompt"],
                    "responses": [
                        {
                            "response": {
                                "role": "model",
                                "parts": [{"text": final_text}],
                            }
                        }
                    ],
                    "reference": case["reference"],
                    "expected_memory_facts": case["expected_memory_facts"],
                    "consolidated_memories": facts,
                    "agent_data": {
                        "agents": {
                            "k8s_agent": {
                                "agent_id": "k8s_agent",
                                "agent_type": "LlmAgent",
                            }
                        },
                        "turns": [
                            {
                                "turn_index": 0,
                                "events": [
                                    {
                                        "author": "user",
                                        "content": case["prompt"],
                                    },
                                    *model_events,
                                ],
                            }
                        ],
                    },
                }
            )
            print(f"  [Done] Captured {len(final_text)} chars, {len(model_events)} event(s).")
    finally:
        if not args.keep_memories:
            print("\n=== Cleaning up synthetic eval memories ===")
            for uid in created_user_ids:
                mems = list(
                    client.agent_engines.memories.list(
                        name=engine_name,
                        config={"filter": f'scope.user_id="{uid}"'},
                    )
                )
                for m in mems:
                    client.agent_engines.memories.delete(name=m.name)
                print(f"  Deleted {len(mems)} memory(ies) for {uid}")

    output_path.write_text(json.dumps({"eval_cases": graded_cases}, indent=2))
    print(f"\nWrote {len(graded_cases)} trace(s) to {output_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="GCP project ID")
    parser.add_argument("--location", default="us-east1", help="GCP region")
    parser.add_argument("--engine-name", default=None, help="Full Reasoning Engine resource name")
    parser.add_argument(
        "--dataset",
        default="tests/eval/datasets/memory-bank-dataset.json",
        help="Path to Memory Bank eval dataset JSON",
    )
    parser.add_argument(
        "--output",
        default="artifacts/memory_bank_traces/traces.json",
        help="Output path for generated traces",
    )
    parser.add_argument(
        "--keep-memories",
        action="store_true",
        help="Keep synthetic eval memories instead of deleting them in cleanup",
    )
    args = parser.parse_args()
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
