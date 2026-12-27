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

FROM python:3.12-slim

WORKDIR /code

# Install only the lightweight runtime dependencies needed by the MCP server
RUN pip install --no-cache-dir \
    "mcp>=1.20.0,<2.0.0" \
    "kubernetes>=31.0.0,<37.0.0" \
    "google-auth>=2.35.0,<3.0.0" \
    "uvicorn>=0.34.0,<1.0.0"

# Copy only app/tools.py with an empty app/__init__.py to avoid importing ADK
RUN mkdir -p /code/app && touch /code/app/__init__.py
COPY ./app/tools.py /code/app/tools.py
COPY ./mcp_server/__init__.py ./mcp_server/server.py /code/mcp_server/

ENV PYTHONUNBUFFERED=1
ENV PORT=8080

# Run as non-root numeric UID so Kubernetes runAsNonRoot verification succeeds
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin appuser
USER 10001

EXPOSE 8080

CMD ["uvicorn", "mcp_server.server:app", "--host", "0.0.0.0", "--port", "8080"]
