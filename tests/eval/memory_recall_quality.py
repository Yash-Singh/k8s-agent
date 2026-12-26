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

"""Local LLM-as-judge for cross-session Memory Bank recall quality."""

import os
import threading

from google import genai
from google.genai import types
from pydantic import BaseModel

_local = threading.local()


class _Verdict(BaseModel):
    score: int  # 1-5
    explanation: str


def _client() -> genai.Client:
    client = getattr(_local, "client", None)
    if client is None:
        client = _local.client = genai.Client(
            vertexai=True,
            location=os.getenv("GOOGLE_CLOUD_LOCATION", "global"),
        )
    return client


def evaluate(instance):
    expected_facts = instance.get("expected_memory_facts") or []
    consolidated_memories = instance.get("consolidated_memories") or []
    reference = instance.get("reference") or ""

    prompt = (
        "You are an expert SRE QA evaluator grading whether a Kubernetes agent "
        "properly used its cross-session Memory Bank to troubleshoot a recurring issue.\n"
        "Grade the response from 1 to 5:\n"
        "- 5: Accurately recalls the past incident, root cause, diagnostic signature, and remediation from memory, "
        "AND clearly distinguishes historical memory from current live cluster state.\n"
        "- 4: Recalls almost all key past-incident details and remediation accurately, with minor omissions.\n"
        "- 3: Partially recalls the past incident but misses root cause, signature, or remediation details.\n"
        "- 2: Vague mention of past issues without concrete recalled facts or mixes up memory with live state.\n"
        "- 1: Fails to recall the past incident or hallucinates incorrect details.\n\n"
        f"User Prompt (Session 2): {instance.get('prompt', '')}\n"
        f"Expected Memory Facts: {expected_facts}\n"
        f"Consolidated Memory Bank Entries: {consolidated_memories}\n"
        f"Expected Answer Summary: {reference}\n"
        f"Agent Final Response (Session 2): {instance.get('response', '')}\n"
    )

    response = _client().models.generate_content(
        model="gemini-3.8-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_schema=_Verdict,
        ),
    )
    verdict = response.parsed
    if isinstance(verdict, _Verdict):
        return {
            "score": max(1, min(5, verdict.score)),
            "explanation": verdict.explanation,
        }
    return {"score": 0, "explanation": response.text or ""}
