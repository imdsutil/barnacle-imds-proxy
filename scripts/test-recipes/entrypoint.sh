#!/usr/bin/env bash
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

# Role is chosen by the first argument, so one image serves every job the
# harness needs inside a container.
set -euo pipefail
role="$1"; shift

case "$role" in
  bash-recipe)
    # $1 is the mounted recipe, $2 the port it should listen on.
    exec bash "$1" "$2"
    ;;
  pwsh-recipe)
    # HttpListener binds loopback inside the container, so bridge 0.0.0.0 to
    # it or nothing outside the container can reach it.
    pwsh -NoProfile -File "$1" &
    for _ in $(seq 1 30); do
      (echo > /dev/tcp/127.0.0.1/8080) 2>/dev/null && break
      sleep 1
    done
    exec socat TCP-LISTEN:80,reuseaddr,fork TCP:127.0.0.1:8080
    ;;
  shim)
    exec python3 /shim.py "$@"
    ;;
  client)
    exec /venv/bin/python "/clients/$1" "${@:2}"
    ;;
  *)
    echo "unknown role: $role" >&2
    exit 2
    ;;
esac
