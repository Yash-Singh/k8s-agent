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

"""Shared Agent Platform Memory Bank configuration for k8s-agent."""

from agentplatform._genai.types import (
    ManagedTopicEnum,
)
from agentplatform._genai.types import (
    MemoryBankCustomizationConfig as CustomizationConfig,
)
from agentplatform._genai.types import (
    MemoryBankCustomizationConfigMemoryTopic as MemoryTopic,
)
from agentplatform._genai.types import (
    MemoryBankCustomizationConfigMemoryTopicCustomMemoryTopic as CustomMemoryTopic,
)
from agentplatform._genai.types import (
    MemoryBankCustomizationConfigMemoryTopicManagedMemoryTopic as ManagedMemoryTopic,
)
from agentplatform._genai.types import (
    ReasoningEngineContextSpecMemoryBankConfig as MemoryBankConfig,
)

# Define which memory topics Memory Bank should extract and persist across
# Kubernetes investigation sessions.
memory_bank_config = MemoryBankConfig(
    customization_configs=[
        CustomizationConfig(
            memory_topics=[
                MemoryTopic(
                    custom_memory_topic=CustomMemoryTopic(
                        label="kubernetes_incidents",
                        description=(
                            "Details of past Kubernetes incidents including cluster/namespace, "
                            "resource kind and name (pods, deployments, nodes), failure status "
                            "(e.g., OOMKilled, ImagePullBackOff, CrashLoopBackOff, NodePressure), "
                            "diagnostic signature, root cause, key error messages, and timestamps."
                        ),
                    ),
                ),
                MemoryTopic(
                    custom_memory_topic=CustomMemoryTopic(
                        label="remediations_and_resolutions",
                        description=(
                            "Actions taken to resolve or mitigate past Kubernetes incidents, "
                            "including rollbacks, image tag changes, configuration/resource patches, "
                            "commands executed, and whether the fix resolved the issue."
                        ),
                    ),
                ),
                MemoryTopic(
                    custom_memory_topic=CustomMemoryTopic(
                        label="cluster_topology_and_patterns",
                        description=(
                            "Recurring Kubernetes failure patterns, fragile or frequently restarting "
                            "workloads, node capacity or taint quirks, namespace naming conventions, "
                            "and environment-specific operational context."
                        ),
                    ),
                ),
                MemoryTopic(
                    managed_memory_topic=ManagedMemoryTopic(
                        managed_topic_enum=ManagedTopicEnum.KEY_CONVERSATION_DETAILS,
                    ),
                ),
                MemoryTopic(
                    managed_memory_topic=ManagedMemoryTopic(
                        managed_topic_enum=ManagedTopicEnum.EXPLICIT_INSTRUCTIONS,
                    ),
                ),
            ],
        ),
    ],
)
