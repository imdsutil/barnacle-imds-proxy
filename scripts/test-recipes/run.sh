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

# Verify every recipe in docs/recipes.md against the SDK it targets.
#
# Usage: run.sh [recipe ...]     default: all of them

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
RECIPES_MD="$REPO/docs/recipes.md"
BLOCKS="$HERE/blocks"
VENV="$HERE/.venv"

require() {
  command -v "$1" >/dev/null 2>&1 || {
    echo "missing dependency: $1${2:+ ($2)}" >&2
    exit 2
  }
}

require docker
require go "needed for the GCP Go client"
require python3
require socat "the recipes use it to serve requests"
require jq "the recipes use it to read labels"

echo "==> extracting recipe blocks from docs/recipes.md"
rm -rf "$BLOCKS"
python3 "$HERE/extract.py" "$RECIPES_MD" "$BLOCKS"

echo "==> syntax checking every bash block"
for f in "$BLOCKS"/*.sh; do
  bash -n "$f" || { echo "syntax error in $(basename "$f")" >&2; exit 1; }
done

if [[ ! -x "$VENV/bin/python" ]]; then
  echo "==> creating the client virtualenv"
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install --quiet --disable-pip-version-check \
    botocore google-auth azure-identity \
    alibabacloud_credentials tencentcloud-sdk-python-common
fi

# Built after extraction so the image carries the blocks just extracted.
echo "==> building the recipe test image"
docker build --quiet -t barnacle-recipe-test "$HERE" >/dev/null

echo "==> running recipes against their SDKs"
exec python3 -u "$HERE/verify.py" "$@"
