# Recipe verification

Runs every recipe in `docs/recipes.md` against the cloud SDK it targets.

```shell
make test-recipes                 # all six recipes, bash and PowerShell
make test-recipes RECIPES="gcp"   # one recipe
```

Needs `docker`, `go`, `python3`, `socat` and `jq`. It is deliberately not part
of `make test`, because it installs five SDKs and pulls a PowerShell image.
CI runs it only when `docs/recipes.md` or this directory changes.

## What it does

1. `extract.py` pulls all twelve code blocks out of the **committed**
   `docs/recipes.md`. Never a copy adapted to make it work: three recipes
   shipped broken for months because they were only ever tested against a
   reimplementation rather than the text the docs publish.
2. Each bash block is syntax checked with `bash -n`.
3. Each recipe is started and driven by the provider's real SDK, with a stub
   cloud CLI on `PATH` so no cloud account is needed.

Nothing retries. The recipes used to serve one request per `nc` invocation and
were unreachable while the port rebound, and a retrying harness hid it.

Ports, container names and network names are all per run, so two runs on one
machine do not collide and a listener left by an interrupted run cannot be
mistaken for the recipe under test. What each bash recipe printed is kept in
`logs/`, and the tail of it appears in the failure message when a recipe never
starts.

## How each provider is reached

| Provider | Client | Mechanism |
|---|---|---|
| AWS | botocore | `InstanceMetadataFetcher(base_url=...)` |
| GCP | google-auth **and** the Go metadata client | `GCE_METADATA_HOST` and `GCE_METADATA_IP` |
| Azure | azure-identity | `AZURE_POD_IDENTITY_AUTHORITY_HOST` |
| Alibaba | alibabacloud-credentials | hardcodes `100.100.100.200`, so a Docker network |
| Tencent | tencentcloud-sdk | hardcodes its DNS name, so a Docker network plus `--add-host` |
| Multi-cloud | botocore and azure-identity | one recipe, two label sets |

Both Google clients run on purpose. `google-auth` reads the service account
recursively while the Go client asks for
`instance/service-accounts/default/email` directly, so a recipe can satisfy
one and 404 the other. That is a real bug this harness found.

`shim.py` stands in for the barnacle proxy: it injects `x-container-labels`,
rewrites `Host` so a PowerShell `HttpListener` accepts the request, and forces
`Connection: close` because the shim serves one request per connection.

## What a green run does and does not mean

**Verified.** Each recipe speaks its provider's metadata protocol well enough
that the real SDK completes credential resolution: paths, methods, headers,
status codes and body shapes.

**Verified, per label.** Each container label a recipe reads is checked by
embedding its value in what the stub returns and asserting the value comes
back through the SDK. An earlier version of this harness claimed to verify
labels while four of the five stubs ignored their arguments, so a recipe that
dropped a label passed. If you add a label, add the echo and the assertion
with it, or the coverage is imaginary.

**Not verified.** That each recipe's `jq` correctly parses the real CLI's
output. The stubs emit the documented response shape, so a recipe reading a
field from the wrong level agrees with the stub and passes. The Tencent
`ExpiredTime` and `AccountId` handling rests on the documented API, not on
captured `tccli` output. Closing that gap needs recorded real CLI output,
which needs an account per provider.

**Not verified.** Anything requiring real cloud credentials. No account is
used and none is needed.

One quirk worth knowing: the Go metadata client reports `OnGCE` true whenever
`GCE_METADATA_HOST` is set, so it does not by itself prove the recipe sends
`Metadata-Flavor: Google`. The harness asserts that header explicitly, and
`google-auth` fails detection without it.

## Adding a recipe

Add the section heading to `SECTIONS` in `extract.py`, write a client under
`clients/`, and add a `check_*` function plus a `CHECKS` entry in `verify.py`.

Two rules `extract.py` enforces, because breaking either used to ship an
unverified recipe silently:

- Every ` ```bash ` and ` ```powershell ` block in `docs/recipes.md` must sit
  under a registered section. Fence prose snippets as ` ```shell ` so they are
  not read as a recipe.
- A recipe section may hold only one block per language. Extraction takes the
  first, so a second would never be verified.

Do not name a client after the SDK's own package: `clients/azure.py` shadows
the real `azure` namespace package and breaks the import.

## Stubs must echo what they were given

A stub that returns a constant cannot tell a recipe that honours a label from
one that drops it, because the stub supplies the value either way. Every stub
embeds the arguments it received into the value it returns, and the assertions
check for them. `stubs/az` is the clearest example.

The same trap applies to fallbacks. `stubs/gcloud` returns
`fallback-account@stub-project...` from `config get-value account`,
deliberately different from the service account label the harness injects. It
used to return the same address, which is why the GCP label check could not
fail.
