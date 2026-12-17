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

"""Stands in for the barnacle proxy in front of a recipe.

It does the three things the proxy's presence implies, and nothing else:

1. Injects `x-container-labels`, which is how a recipe learns which profile,
   role or service account to use.
2. Rewrites `Host`. PowerShell recipes use HttpListener, which routes by the
   Host header and only accepts the prefixes it registered. The real proxy
   forwards to the configured URL, so the Host matches there naturally.
3. Forces `Connection: close`. This shim handles one request per connection
   while botocore reuses connections.

Usage: shim.py LISTEN_PORT TARGET HOST [LABELS_JSON]
  TARGET is "port" for 127.0.0.1, or "host:port".
"""

import socket
import socketserver
import sys

LISTEN = int(sys.argv[1])
_target = sys.argv[2]
TARGET = (
    (_target.split(":")[0], int(_target.split(":")[1]))
    if ":" in _target
    else ("127.0.0.1", int(_target))
)
HOST = sys.argv[3]
LABELS = sys.argv[4] if len(sys.argv) > 4 else ""


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = self.request.recv(4096)
            if not chunk:
                break
            data += chunk
        if not data:
            return

        head, _, rest = data.partition(b"\r\n\r\n")
        lines = [
            line
            for line in head.split(b"\r\n")
            if not line.lower().startswith(b"host:")
            and not line.lower().startswith(b"connection:")
        ]
        lines.insert(1, b"Host: " + HOST.encode())
        lines.insert(2, b"Connection: close")
        if LABELS:
            lines.insert(3, b"x-container-labels: " + LABELS.encode())

        # HttpListener answers a body-less PUT with 411 unless a length is set.
        method = lines[0].split(b" ")[0]
        has_length = any(l.lower().startswith(b"content-length:") for l in lines[1:])
        if method in (b"PUT", b"POST") and not has_length:
            lines.append(b"Content-Length: 0")

        upstream = socket.create_connection(TARGET, 5)
        upstream.sendall(b"\r\n".join(lines) + b"\r\n\r\n" + rest)
        while True:
            chunk = upstream.recv(4096)
            if not chunk:
                break
            self.request.sendall(chunk)
        upstream.close()


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    Server(("0.0.0.0", LISTEN), Handler).serve_forever()
