<img src="logo.svg" width="128" alt="Barnacle IMDS Proxy">

# Barnacle IMDS Proxy

In the cloud, your app learns about its environment from the machine it runs on. The AWS, GCP or Azure SDK asks the instance metadata service (IMDS) at `169.254.169.254` for credentials, and for facts like the region, project ID and instance ID. The platform answers, so your code, image and config hold no keys and no per-environment settings.

On your development machine, nothing answers that address, and the same container can't find its credentials or its region. So you work around it: keys and settings in environment variables, `~/.aws` mounted into the container, or a "local mode" in your code. Each of these makes local runs differ from the cloud, and the first two put keys where they shouldn't be.

With Barnacle, the container runs locally the same way it does in the cloud. Its SDK asks `169.254.169.254` as usual, and an IMDS server on your machine answers. A label on each container can give it its own identity and settings, so you don't change code or store keys.

Barnacle is a Docker Desktop extension. It doesn't work with plain Docker Engine or Podman. You run the IMDS server yourself. It usually gets credentials from the cloud CLI you're already signed in to, so the container gets short-lived credentials from your own login. To start, copy a short script from [docs/recipes.md](docs/recipes.md). For more control, use [imds-server](https://github.com/imdsutil/imds-server), or a provider-specific server such as [gce_metadata_server](https://github.com/salrashid123/gce_metadata_server) for GCP.

Barnacle's Containers tab lists each labeled container and shows whether it's connected to each IMDS address. Expand a container's row to see its recent IMDS requests, newest first, with the headers your IMDS server received and what it sent back. Barnacle hides the values of headers and JSON fields whose names suggest a secret, such as tokens and secret keys. In this example, the AWS CLI in a labeled container fetches an IMDSv2 token, the region, its role name and its credentials:

<p align="center">
  <img src="docs/images/request-log.gif" width="75%" alt="Barnacle's Containers tab in Docker Desktop. A labeled container appears, its row expands to list its IMDS requests, and the credentials request opens to show the headers and the response with secret values redacted.">
</p>

## How it compares

| Approach | App code changes? | Secrets in Dockerfile/Compose? | Per-container identity? | Multi-cloud? |
|---|---|---|---|---|
| Static env vars (`AWS_ACCESS_KEY_ID`, etc.) | None | Yes, env vars per container | Yes, but a static key per container | Yes, but each provider needs its own variables |
| Credential files mounted (`~/.aws`) | None | No, a mount path, not key material | Yes, via `AWS_PROFILE` (or similar), but often breaks SSO and `credential_process` unless the token cache and helper binaries are present in the container | AWS only without extra tooling |
| aws-vault | None | No | One identity per `exec` invocation, so services in one Compose file share it | AWS only |
| LocalStack[^1] | Yes, your code must target a different endpoint | No | No | AWS only |
| **Barnacle + IMDS server** | **None** | **No** | **Yes, via container labels** | **Yes, the IMDS server routes by label**[^2] |

[^1]: LocalStack solves a different problem. It mocks AWS services locally so you can test without calling real APIs. It doesn't provide real credentials, and your code must target a different endpoint.

[^2]: Some providers need an extra host entry on the container. See [Providers that also need a host entry](#providers-that-also-need-a-host-entry).

## Requirements

- Docker Desktop on macOS, Windows or Linux. Barnacle doesn't work with plain Docker Engine or Podman.
- An IMDS server on your machine. Each recipe in [docs/recipes.md](docs/recipes.md) lists what it needs, such as the provider's CLI, `socat` and `jq`. The bash scripts need bash 4 or later. macOS includes bash 3.2, so install a newer bash first.

## Install

Barnacle is not in the Docker Desktop Extensions Marketplace. Install it from a terminal:

<!-- x-release-please-start-version -->
```bash
docker extension install imdsutil/barnacle-imds-proxy:1.0.0
```
<!-- x-release-please-end -->

Docker Desktop asks you to confirm. When the install finishes, **Barnacle IMDS Proxy** appears under **Extensions** in the Docker Desktop sidebar.

If Docker Desktop refuses the install, clear **Settings > Extensions > Allow only extensions distributed through the Docker Marketplace**. Then run the command again.

## Quick start

1. Start your IMDS server. To try Barnacle, copy a script from [docs/recipes.md](docs/recipes.md) and run it. The recipe scripts listen on port 8080, so your IMDS server URL is `http://localhost:8080`.

2. In Docker Desktop, select **Barnacle IMDS Proxy** under **Extensions** in the sidebar. Then select the **Settings** tab.

   - In **IMDS server URL**, enter your IMDS server URL. You can use `localhost` or `127.0.0.1`. Barnacle rewrites both to `host.docker.internal`.
   - Under **IMDS Addresses**, review the addresses to intercept. The list starts with `169.254.169.254`, which AWS, Azure and GCP use. To add another address, such as `fd00:ec2::254` for AWS IPv6, enter it in **IP address** and press Enter. You can add one address per /24 (IPv4) or /64 (IPv6) subnet. See [Common addresses](#common-addresses).
   - Select **Save Settings**. The message "Settings saved" appears.

3. Add the label `imds-proxy.enabled=true` to your container. Your IMDS server can read other labels to choose the container's identity. The AWS recipe reads `AWS_PROFILE` and `AWS_DEFAULT_REGION`:

   ```yaml
   services:
     my-app:
       image: my-app:latest
       labels:
         - "imds-proxy.enabled=true"
         - "AWS_PROFILE=my-profile"
   ```

   Or with `docker run`:

   ```bash
   docker run --label imds-proxy.enabled=true --label AWS_PROFILE=my-profile my-app:latest
   ```

   Docker can't add a label to an existing container, so recreate the container, for example with `docker compose up -d`. Also remove any credentials that the SDK checks before IMDS, such as `AWS_*` variables, `GOOGLE_APPLICATION_CREDENTIALS` or a mounted `~/.aws` folder. When the SDK finds credentials there, it doesn't ask IMDS.

4. Check that it works. Start the container and make your app call a cloud API. In the **Containers** tab, the container's row shows a chip for each IMDS address. A green chip means the container is connected to that address. Expand the row. **Recent IMDS requests** lists each request with its status. Status 502 means Barnacle can't reach your IMDS server. Status 503 means no IMDS server URL is saved. For other problems, see [docs/troubleshooting.md](docs/troubleshooting.md).

## Common addresses

Barnacle intercepts any IPv4 or IPv6 address you add in the Settings tab, one per /24 or /64 subnet. These are the IMDS addresses of common providers:

| Provider       | Address               | Protocol |
|----------------|-----------------------|----------|
| AWS / Azure / GCP | `169.254.169.254` | IPv4 |
| AWS            | `fd00:ec2::254`       | IPv6     |
| OpenStack      | `fd00:a9fe:a9fe::254` | IPv6     |
| Alibaba Cloud  | `100.100.100.200`     | IPv4     |
| Tencent Cloud  | `169.254.0.23`        | IPv4     |

### Providers that also need a host entry

Some SDKs reach the IMDS by DNS name instead of by address. For these SDKs, intercepting the address isn't enough. Also map the name to the intercepted address:

```bash
docker run --add-host metadata.google.internal:169.254.169.254 ...   # GCP
docker run --add-host metadata.tencentyun.com:169.254.0.23 ...       # Tencent Cloud
```

In Compose, use `extra_hosts`. For GCP you can set `GCE_METADATA_HOST` on the container instead.

GCP Go SDKs use the address and need no host entry. GCP Python SDKs, including `gcloud`, need it. Tencent SDKs always use the DNS name.

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/how-it-works-dark.svg">
  <img src="docs/images/how-it-works-light.svg" alt="How Barnacle routes an IMDS request. Inside the Docker Desktop VM, your container sends its IMDS request to the Barnacle proxy at 169.254.169.254. The proxy adds headers that identify the container and forwards the request to your IMDS server on your machine. Your IMDS server gets credentials from your cloud CLI login. The Barnacle controller connects each labeled container to the IMDS network.">
</picture>

Barnacle runs two containers inside the Docker Desktop VM:

- The **controller** watches Docker events. It creates one Docker bridge network for each /24 (IPv4) or /64 (IPv6) subnet and names it after the subnet, for example `.imds-169.254.169.0`. When a labeled container is created, the controller connects it to those networks, so they're usually ready before the container's process starts. If a labeled container starts before the controller connects it, for example because it was created while the controller was down, the controller pauses the container, connects it, then unpauses it.
- The **proxy** listens on port 80 of each configured IMDS address and forwards each request to your IMDS server. It adds three headers so your IMDS server knows which container made the request: `X-Container-Id`, `X-Container-Name` and `X-Container-Labels`, which holds all the container's labels as one JSON object. The method, path, query string, body and other end-to-end headers pass through, so the IMDSv2 token exchange (`PUT /latest/api/token`) and provider headers such as `Metadata-Flavor: Google` reach your IMDS server. The `Host` header changes to your IMDS server's host.

For the full technical description, see [docs/architecture.md](docs/architecture.md).

## Troubleshooting

See [docs/troubleshooting.md](docs/troubleshooting.md).

## Related projects

These projects also give local containers AWS credentials through `169.254.169.254`. They identify the calling container by its source IP and serve the credentials themselves, so you use one of them instead of Barnacle. All are AWS only.

- [go-metadataproxy](https://github.com/jippi/go-metadataproxy)
- [docker-ec2-metadata](https://github.com/compwright/docker-ec2-metadata)
- [metadataproxy](https://github.com/lyft/metadataproxy) (archived November 2025)

## Development

See [DEVELOPMENT.md](DEVELOPMENT.md).

## Accessibility

The Barnacle UI targets [WCAG 2.1 Level AA](https://www.w3.org/TR/WCAG21/) conformance. To report an accessibility issue, [open a GitHub issue](https://github.com/imdsutil/barnacle-imds-proxy/issues).

## License

Apache 2.0. See [LICENSE](LICENSE).
