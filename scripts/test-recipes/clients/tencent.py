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

"""Drive a recipe with the real Tencent SDK. Usage: tencent.py"""

import sys

from tencentcloud.common import credential

try:
    got = credential.CVMRoleCredential().get_credential()
except Exception as exc:  # noqa: BLE001 - the SDK raises several types here
    # A non-numeric ExpiredTime surfaces here as a TypeError, because the SDK
    # subtracts that field from the current time.
    print(f"FAIL {type(exc).__name__}: {str(exc)[:200]}")
    sys.exit(1)

if not got or not got.secretId:
    print("FAIL SDK resolved no secretId")
    sys.exit(1)
print(f"OK secretId={got.secretId}")
