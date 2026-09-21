# Copyright 2026 Matt Miller
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# One image playing four roles, so the harness needs one build rather than
# four: it runs a bash recipe, runs a PowerShell recipe, runs the proxy shim,
# and runs the SDK clients. Alibaba and Tencent need all of those on one
# Docker network, because their SDKs hardcode the metadata endpoint and
# cannot be pointed at a local port.
FROM mcr.microsoft.com/powershell:latest

RUN apt-get update -qq \
    && apt-get install -y -qq --no-install-recommends \
        bash socat jq curl python3 python3-pip python3-venv \
    && rm -rf /var/lib/apt/lists/*

RUN python3 -m venv /venv \
    && /venv/bin/pip install --no-cache-dir -q \
        botocore google-auth azure-identity \
        alibabacloud_credentials tencentcloud-sdk-python-common

# Extracted from docs/recipes.md before the build, so the image always
# carries exactly what the committed docs publish.
COPY blocks/ /blocks/
COPY stubs/ /usr/local/bin/
COPY clients/ /clients/
COPY shim.py /shim.py
COPY entrypoint.sh /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
