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

package main

import (
	"context"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func clearHistory(t *testing.T) {
	t.Helper()
	reset := func() {
		history.Lock()
		history.m = map[string][]requestRecord{}
		history.Unlock()
	}
	reset()
	t.Cleanup(reset)
}

// withBackendContainer makes every lookup return container abc123.
func withBackendContainer(t *testing.T) {
	t.Helper()
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"containerId":"abc123","name":"/app","labels":{"imds-proxy.enabled":"true"}}`))
	}))
	t.Cleanup(backend.Close)
	originalDial := backendDial
	backendDial = func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "tcp", backend.Listener.Addr().String())
	}
	t.Cleanup(func() { backendDial = originalDial })
}

func withForwardURL(t *testing.T, url string) {
	t.Helper()
	original := getForwardURL()
	setForwardURL(url)
	t.Cleanup(func() { setForwardURL(original) })
}

func imdsRequest(t *testing.T, method, path string, header http.Header) {
	t.Helper()
	req := httptest.NewRequest(method, "http://169.254.169.254"+path, nil)
	req.RemoteAddr = "10.0.0.9:1234"
	for k, v := range header {
		req.Header[k] = v
	}
	handleRequest(httptest.NewRecorder(), req)
}

func getHistory(t *testing.T, containerID string) []requestRecord {
	t.Helper()
	rec := httptest.NewRecorder()
	handleRequests(rec, httptest.NewRequest(http.MethodGet, "/requests?containerId="+containerID, nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("want 200 from /requests, got %d", rec.Code)
	}
	var records []requestRecord
	if err := json.Unmarshal(rec.Body.Bytes(), &records); err != nil {
		t.Fatalf("decode /requests: %v", err)
	}
	return records
}

func TestHistoryRecordsForwardedRequestWithSecretsRedacted(t *testing.T) {
	ensureClearCache(t)
	clearHistory(t)
	withBackendContainer(t)
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"AccessKeyId":"AKIAEXAMPLE","SecretAccessKey":"s3cr3t","Token":"t0k3n","Expiration":"2026-12-14T00:00:00Z"}`))
	}))
	defer upstream.Close()
	withForwardURL(t, upstream.URL)

	imdsRequest(t, http.MethodGet, "/latest/meta-data/iam/security-credentials/dev", http.Header{
		"X-Aws-Ec2-Metadata-Token": {"imds-session-token"},
	})

	records := getHistory(t, "abc123")
	if len(records) != 1 {
		t.Fatalf("want 1 record, got %d", len(records))
	}
	r := records[0]
	if r.Method != http.MethodGet || r.Path != "/latest/meta-data/iam/security-credentials/dev" || r.Status != http.StatusOK {
		t.Errorf("want GET .../dev 200, got %s %s %d", r.Method, r.Path, r.Status)
	}
	for _, secret := range []string{"s3cr3t", "t0k3n", "imds-session-token"} {
		raw, _ := json.Marshal(r)
		if strings.Contains(string(raw), secret) {
			t.Errorf("want %q redacted, record: %s", secret, raw)
		}
	}
	if !strings.Contains(r.ResponseBody, "AKIAEXAMPLE") || !strings.Contains(r.ResponseBody, "2026-12-14T00:00:00Z") {
		t.Errorf("want key id and expiration kept, got %s", r.ResponseBody)
	}
	if got := r.RequestHeaders.Get("X-Container-Id"); got != "abc123" {
		t.Errorf("want X-Container-Id sent to server recorded, got %q", got)
	}
}

func TestHistoryRecordsProxySideFailures(t *testing.T) {
	ensureClearCache(t)
	clearHistory(t)
	withBackendContainer(t)

	withForwardURL(t, "")
	imdsRequest(t, http.MethodGet, "/latest/meta-data/", nil)
	withForwardURL(t, "http://127.0.0.1:1") // connection refused
	imdsRequest(t, http.MethodGet, "/latest/meta-data/", nil)

	records := getHistory(t, "abc123")
	if len(records) != 2 {
		t.Fatalf("want 2 records, got %d", len(records))
	}
	// Newest first.
	if records[0].Status != http.StatusBadGateway || records[0].Error == "" {
		t.Errorf("want 502 with error first, got %d %q", records[0].Status, records[0].Error)
	}
	if records[1].Status != http.StatusServiceUnavailable || records[1].Error == "" {
		t.Errorf("want 503 with error second, got %d %q", records[1].Status, records[1].Error)
	}
}

func TestHistoryKeepsLastRecordsPerContainer(t *testing.T) {
	clearHistory(t)
	for i := 0; i < historyPerContainer+5; i++ {
		recordRequest("abc123", requestRecord{Status: i})
	}
	records := getHistory(t, "abc123")
	if len(records) != historyPerContainer {
		t.Fatalf("want %d records, got %d", historyPerContainer, len(records))
	}
	if records[0].Status != historyPerContainer+4 {
		t.Errorf("want newest record first, got status %d", records[0].Status)
	}
}

func TestRedactBody(t *testing.T) {
	tests := []struct {
		name, path, body string
		want, wantGone   string
	}{
		{"gcp token json", "/computeMetadata/v1/instance/service-accounts/default/token",
			`{"access_token":"ya29.secret","expires_in":3599}`, `"expires_in":3599`, "ya29.secret"},
		{"nested json", "/x", `{"outer":{"client_secret":"abc"}}`, `"outer"`, "abc"},
		{"raw imdsv2 token", "/latest/api/token", "AQAEAraw-session-token", redacted, "AQAEAraw"},
		{"raw identity jwt", "/computeMetadata/v1/instance/service-accounts/default/identity", "eyJhbGciOi", redacted, "eyJ"},
		{"plain text kept", "/latest/meta-data/iam/security-credentials/", "dev", "dev", ""},
	}
	for _, tt := range tests {
		got := redactBody(tt.path, []byte(tt.body), false)
		if !strings.Contains(got, tt.want) || (tt.wantGone != "" && strings.Contains(got, tt.wantGone)) {
			t.Errorf("%s: redactBody = %q, want it to contain %q and not %q", tt.name, got, tt.want, tt.wantGone)
		}
	}
	if got := redactBody("/x", []byte(`{"cut off`), true); got != redacted {
		t.Errorf("want a truncated non-JSON body redacted, got %q", got)
	}
}
