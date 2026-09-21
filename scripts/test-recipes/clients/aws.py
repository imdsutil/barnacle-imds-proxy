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

"""Drive a recipe with real botocore. Usage: aws.py BASE_URL"""

import sys

from botocore.credentials import InstanceMetadataProvider
from botocore.utils import InstanceMetadataFetcher

base = sys.argv[1]
provider = InstanceMetadataProvider(
    iam_role_fetcher=InstanceMetadataFetcher(timeout=5, num_attempts=1, base_url=base)
)
creds = provider.load()
if creds is None:
    print("FAIL botocore resolved no credentials")
    sys.exit(1)
if not creds.access_key:
    print("FAIL botocore returned an empty access key")
    sys.exit(1)
print(f"OK access_key={creds.access_key} method={creds.method}")
