// Copyright 2026 Matt Miller
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

// Drives a GCP recipe with the real Go metadata client, which reads
// GCE_METADATA_HOST. It is here alongside the Python client because the two
// fetch different paths: google-auth reads the service account recursively,
// while this one asks for instance/service-accounts/default/email directly.
// A recipe can satisfy one and 404 the other.
package main

import (
	"context"
	"fmt"
	"os"

	"cloud.google.com/go/compute/metadata"
)

func main() {
	ctx := context.Background()
	fail := func(format string, args ...any) {
		fmt.Printf("FAIL "+format+"\n", args...)
		os.Exit(1)
	}

	if !metadata.OnGCE() {
		fail("OnGCE is false, check the Metadata-Flavor header and GET /")
	}
	project, err := metadata.ProjectIDWithContext(ctx)
	if err != nil {
		fail("project-id: %v", err)
	}
	email, err := metadata.EmailWithContext(ctx, "default")
	if err != nil {
		fail("email: %v", err)
	}
	token, err := metadata.GetWithContext(ctx, "instance/service-accounts/default/token")
	if err != nil {
		fail("token: %v", err)
	}
	fmt.Printf("OK project=%s email=%s token=%.24s\n", project, email, token)
}
