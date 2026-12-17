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

"""Drive a recipe with the real Alibaba SDK. Usage: alibaba.py ROLE_NAME"""

import sys

from alibabacloud_credentials.client import Client
from alibabacloud_credentials.models import Config

role = sys.argv[1]
try:
    cred = Client(Config(type="ecs_ram_role", role_name=role)).get_credential()
except Exception as exc:  # noqa: BLE001 - the SDK raises several types here
    print(f"FAIL {type(exc).__name__}: {str(exc)[:200]}")
    sys.exit(1)

if not cred.access_key_id:
    print("FAIL SDK resolved no access key id")
    sys.exit(1)
print(f"OK access_key_id={cred.access_key_id}")
