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
//
// Every value is inspected, not only the error. A recipe that answers the
// right path with the wrong body shape still breaks a real SDK user. The
// email must also be the account the harness asked for: a recipe that ignores
// the GCP_SERVICE_ACCOUNT label and falls back to the active gcloud account
// returns a plausible address that is the wrong identity. Set EXPECT_SA_EMAIL
// to the address the harness injected.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"strings"

	"cloud.google.com/go/compute/metadata"
)

// The service account the harness injects as a GCP_SERVICE_ACCOUNT label.
const defaultExpectedEmail = "stub-sa@stub-project.iam.gserviceaccount.com"

func main() {
	ctx := context.Background()
	fail := func(format string, args ...any) {
		fmt.Printf("FAIL "+format+"\n", args...)
		os.Exit(1)
	}

	expectEmail := os.Getenv("EXPECT_SA_EMAIL")
	if expectEmail == "" {
		expectEmail = defaultExpectedEmail
	}

	if !metadata.OnGCE() {
		fail("OnGCE is false, check the Metadata-Flavor header and GET /")
	}

	project, err := metadata.ProjectIDWithContext(ctx)
	if err != nil {
		fail("project-id: %v", err)
	}
	if project == "" {
		fail("project-id is empty, expected a bare project id")
	}
	if strings.ContainsAny(project, `{}"`) {
		fail("project-id %q looks like JSON, expected a bare project id", project)
	}

	email, err := metadata.EmailWithContext(ctx, "default")
	if err != nil {
		fail("email: %v", err)
	}
	if strings.ContainsAny(email, `{}"`) {
		fail("email %q looks like JSON, expected a bare address such as %q", email, expectEmail)
	}
	if !strings.Contains(email, "@") {
		fail("email %q is not an address, expected %q", email, expectEmail)
	}
	if email != expectEmail {
		fail("email is %q, expected %q, check the GCP_SERVICE_ACCOUNT label is honoured", email, expectEmail)
	}

	token, err := metadata.GetWithContext(ctx, "instance/service-accounts/default/token")
	if err != nil {
		fail("token: %v", err)
	}
	var parsed struct {
		AccessToken string `json:"access_token"`
	}
	if err := json.Unmarshal([]byte(token), &parsed); err != nil {
		fail("token is not a JSON object: %v, got %.60q", err, token)
	}
	if parsed.AccessToken == "" {
		fail("token has no access_token, expected a JSON object with a non-empty access_token, got %.60q", token)
	}

	fmt.Printf("OK project=%s email=%s token=%.24s\n", project, email, parsed.AccessToken)
}
