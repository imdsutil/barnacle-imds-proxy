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
	"bytes"
	"encoding/json"
	"net/http"
	"strings"
	"sync"
	"time"
)

// Recent IMDS requests per container, kept in memory so the UI can show them.
// Secrets are redacted before a record is stored.

const (
	historyPerContainer  = 50
	historyMaxContainers = 100
	maxRecordedBody      = 4 << 10
	redacted             = "[redacted]"
)

type requestRecord struct {
	Time            time.Time   `json:"time"`
	Method          string      `json:"method"`
	Path            string      `json:"path"`
	Status          int         `json:"status"`
	DurationMs      int64       `json:"durationMs"`
	Error           string      `json:"error,omitempty"`
	RequestHeaders  http.Header `json:"requestHeaders,omitempty"`
	ResponseHeaders http.Header `json:"responseHeaders,omitempty"`
	ResponseBody    string      `json:"responseBody,omitempty"`
}

var history = struct {
	sync.Mutex
	m map[string][]requestRecord
}{m: map[string][]requestRecord{}}

func recordRequest(containerID string, rec requestRecord) {
	history.Lock()
	defer history.Unlock()

	recs := history.m[containerID]
	if recs == nil && len(history.m) >= historyMaxContainers {
		// shortcut: drops an arbitrary container's history when full, fine for a local tool; track recency if users hit it
		for id := range history.m {
			delete(history.m, id)
			break
		}
	}
	recs = append(recs, rec)
	if len(recs) > historyPerContainer {
		recs = recs[len(recs)-historyPerContainer:]
	}
	history.m[containerID] = recs
}

// handleRequests serves a container's recent requests, newest first.
func handleRequests(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		w.WriteHeader(http.StatusMethodNotAllowed)
		return
	}

	history.Lock()
	recs := history.m[r.URL.Query().Get("containerId")]
	out := make([]requestRecord, len(recs))
	for i, rec := range recs {
		out[len(recs)-1-i] = rec
	}
	history.Unlock()

	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(out)
}

func isSecretName(name string) bool {
	name = strings.ToLower(name)
	return strings.Contains(name, "secret") || strings.Contains(name, "token") ||
		strings.Contains(name, "password") || strings.Contains(name, "authorization") || strings.Contains(name, "cookie")
}

func redactHeaders(h http.Header) http.Header {
	out := h.Clone()
	for name := range out {
		if isSecretName(name) {
			out[name] = []string{redacted}
		}
	}
	return out
}

// redactBody hides secret JSON fields. A body that is not JSON is shown only
// when it is whole and its path is not a token endpoint, since a raw token
// (IMDSv2 session token, identity JWT) has no field name to match.
func redactBody(path string, body []byte, truncated bool) string {
	var v any
	if json.Unmarshal(body, &v) == nil {
		out, _ := json.Marshal(redactJSON(v))
		return string(out)
	}
	lower := strings.ToLower(path)
	if truncated || strings.Contains(lower, "token") || strings.Contains(lower, "identity") {
		return redacted
	}
	return string(body)
}

func redactJSON(v any) any {
	switch t := v.(type) {
	case map[string]any:
		for k, val := range t {
			if isSecretName(k) {
				t[k] = redacted
			} else {
				t[k] = redactJSON(val)
			}
		}
	case []any:
		for i, val := range t {
			t[i] = redactJSON(val)
		}
	}
	return v
}

// cappedBuffer keeps the first max bytes written to it and drops the rest.
type cappedBuffer struct {
	bytes.Buffer
	max       int
	truncated bool
}

func (b *cappedBuffer) Write(p []byte) (int, error) {
	n := len(p)
	if room := b.max - b.Len(); n > room {
		b.truncated = true
		p = p[:max(room, 0)]
	}
	b.Buffer.Write(p)
	return n, nil
}
