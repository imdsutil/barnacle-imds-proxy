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

"""Drive a recipe with real azure-identity. Usage: azure.py RESOURCE"""

import sys

from azure.identity import ManagedIdentityCredential

resource = sys.argv[1]
try:
    token = ManagedIdentityCredential().get_token(f"{resource}/.default")
except Exception as exc:  # noqa: BLE001 - the SDK raises several types here
    print(f"FAIL {type(exc).__name__}: {str(exc)[:200]}")
    sys.exit(1)

# The stub az echoes back what reached it, so this proves the recipe read the
# query string and the label rather than silently using its fallback.
if resource not in token.token:
    print(f"FAIL recipe did not pass the requested resource through: {token.token}")
    sys.exit(1)
if "clientid[none]" in token.token.lower():
    print(f"FAIL recipe dropped the AZURE_CLIENT_ID label: {token.token}")
    sys.exit(1)
print(f"OK token={token.token}")
