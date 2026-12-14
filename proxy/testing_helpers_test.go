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
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"strings"
)

func init() {
	// Silence logger output during tests unless VERBOSE_TESTS env var is set
	if os.Getenv("VERBOSE_TESTS") == "" {
		log.SetOutput(io.Discard)
	}

	// The proxy rewrites loopback forward URLs to host.docker.internal. Resolve
	// that name to loopback here, as Docker Desktop resolves it to the host, so
	// tests can forward to httptest servers.
	var dialer net.Dialer
	http.DefaultTransport.(*http.Transport).DialContext = func(ctx context.Context, network, addr string) (net.Conn, error) {
		return dialer.DialContext(ctx, network, strings.Replace(addr, "host.docker.internal", "127.0.0.1", 1))
	}
}
