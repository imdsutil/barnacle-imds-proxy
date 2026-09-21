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

"""Drive a recipe with real google-auth. Usage: gcp.py (reads GCE_METADATA_*)"""

import sys

import google.auth
import google.auth.transport.requests as tr
from google.auth.compute_engine import _metadata

req = tr.Request()

# Detection reads the Metadata-Flavor header. A recipe that omits it fails
# here and the client never asks for credentials at all.
if not _metadata.ping(req):
    print("FAIL google-auth detection ping failed, check Metadata-Flavor")
    sys.exit(1)

try:
    creds, project = google.auth.default()
    creds.refresh(req)
except Exception as exc:  # noqa: BLE001 - the SDK raises several types here
    print(f"FAIL {type(exc).__name__}: {str(exc)[:200]}")
    sys.exit(1)

email = getattr(creds, "service_account_email", None)
if not creds.token:
    print("FAIL google-auth resolved no token")
    sys.exit(1)
if not email:
    print("FAIL no service account email, check the recursive route")
    sys.exit(1)
print(f"OK project={project} token={creds.token[:12]} email={email}")
