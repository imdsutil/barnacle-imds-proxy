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

"""Run every recipe in docs/recipes.md against the SDK it targets.

Nothing here retries. The recipes previously used a one-shot `nc` loop that
left the port unbound between requests, and a retrying harness hid it.
"""

import os
import pathlib
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
BLOCKS = HERE / "blocks"
STUBS = HERE / "stubs"
CLIENTS = HERE / "clients"

VENV_PY = HERE / ".venv" / "bin" / "python"
PWSH_IMAGE = "barnacle-recipe-pwsh"
SHIM_HOST = "host.docker.internal:8080"

# Ports are allocated per run rather than fixed. Fixed ports meant two runs on
# one machine collided, and a listener leaked by an interrupted run could be
# mistaken for the recipe under test. The kernel will not hand out a port that
# something already holds, so that whole class is gone. Container and network
# names carry the same run id for the same reason.
RUN_ID = os.getpid()
LOGS = HERE / "logs"


def free_port() -> int:
    """A port nobody is listening on, chosen by the kernel."""
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]

results: list[tuple[str, bool, str]] = []
procs: list[subprocess.Popen] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))
    print(f"  {'ok  ' if ok else 'FAIL'} {name}: {detail}")


def env_with_stubs(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = f"{STUBS}:{env['PATH']}"
    # A real cloud config on the machine must not change the result.
    for leak in ("AWS_PROFILE", "AWS_DEFAULT_REGION", "GOOGLE_APPLICATION_CREDENTIALS"):
        env.pop(leak, None)
    env.update(extra or {})
    return env


def start_recipe(name: str, port: int) -> subprocess.Popen:
    # Kept on disk rather than discarded. A recipe that dies on a syntax error
    # or a missing dependency used to leave nothing but "never listened".
    LOGS.mkdir(parents=True, exist_ok=True)
    log = (LOGS / f"{name}.log").open("w")
    proc = subprocess.Popen(
        ["bash", str(BLOCKS / f"{name}.sh"), str(port)],
        env=env_with_stubs(),
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    procs.append(proc)
    return proc


def recipe_output(name: str, limit: int = 5) -> str:
    """The tail of what a recipe printed, for a failure message."""
    log = LOGS / f"{name}.log"
    if not log.exists():
        return ""
    lines = [l.strip() for l in log.read_text().splitlines() if l.strip()]
    return " | ".join(lines[-limit:])


def start_shim(listen: int, target: str, labels: str = "") -> subprocess.Popen:
    args = [sys.executable, str(HERE / "shim.py"), str(listen), target, SHIM_HOST]
    if labels:
        args.append(labels)
    # Own session, so stop_all can kill its group without killing this process.
    proc = subprocess.Popen(
        args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
    )
    procs.append(proc)
    return proc


def wait_for_port(port: int, timeout: float = 20.0) -> bool:
    import socket

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), 0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def require_listening(what: str, port: int, proc: subprocess.Popen | None = None,
                      log_name: str = "") -> None:
    """An answering port is not proof that we are the one answering.

    A listener leaked by an interrupted run answers just as well, while the
    process started here fails to bind and exits into DEVNULL. The harness
    then tests the leftover instead of the recipe under test and passes.
    """
    if not wait_for_port(port):
        printed = recipe_output(log_name) if log_name else ""
        raise RuntimeError(
            f"{what} never listened on {port}" + (f"; it printed: {printed}" if printed else "")
        )
    if proc is None:
        return
    try:
        proc.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        return
    raise RuntimeError(
        f"{what} exited with {proc.returncode} while {port} still answers: "
        "another process holds that port"
    )


def wait_for_http(base: str, timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, _, _ = http(f"{base}/")
        if status:
            return True
        time.sleep(0.5)
    return False


def stop_all() -> None:
    own_group = os.getpgrp()
    for proc in procs:
        try:
            group = os.getpgid(proc.pid)
            # Never signal our own group. A recipe execs socat, so the child
            # we spawned is not the process that holds the port, and killing
            # the group is the only reliable way to reach it.
            if group != own_group:
                os.killpg(group, signal.SIGKILL)
            else:
                proc.kill()
        except (ProcessLookupError, PermissionError):
            proc.kill()
        except OSError:
            pass
    # Reap them, so the port is released before the next variant rebinds it.
    # No pattern-matching kill runs here: the recipe execs socat, so the child
    # started here is socat itself and killing its group reaches every handler
    # it forked. A `pkill -f TCP-LISTEN:191` also matched ports 191, 1910-1919
    # and 19100-19199 belonging to anything else on the machine. Leftovers from
    # an earlier run are refused by the preflight in main instead.
    for proc in procs:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    procs.clear()


def result_line(output: str) -> str:
    """The client's verdict, not whatever warning the SDK printed last."""
    lines = [l.strip() for l in output.strip().splitlines() if l.strip()]
    for line in reversed(lines):
        if line.startswith(("OK", "FAIL")):
            return line
    return lines[-1] if lines else "no output"


def run_client(script: str, args: list[str], env: dict[str, str]) -> tuple[bool, str]:
    proc = subprocess.run(
        [str(VENV_PY), str(CLIENTS / script), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    return proc.returncode == 0, result_line(proc.stdout + proc.stderr)


def http(url: str, method: str = "GET", labels: str = "") -> tuple[int, dict, str]:
    req = urllib.request.Request(url, method=method)
    if labels:
        req.add_header("x-container-labels", labels)
    if method in ("PUT", "POST"):
        req.data = b""
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, dict(resp.headers), resp.read().decode(errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode(errors="replace")
    except Exception as exc:  # noqa: BLE001 - a refused connection is a result
        return 0, {}, str(exc)


IMAGE = "barnacle-recipe-test"
CONTAINERS: list[str] = []
NETWORKS: list[str] = []


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check)


def start_container(name: str, *args: str, net: str = "", ip: str = "", publish: str = "") -> None:
    # Registered before it exists, so a create that fails or is interrupted
    # halfway is still cleaned up rather than left for the next run to trip on.
    CONTAINERS.append(name)
    docker("rm", "-f", name, check=False)
    cmd = ["run", "-d", "--name", name, "--add-host", "host.docker.internal:127.0.0.1"]
    if net:
        cmd += ["--network", net]
    if ip:
        cmd += ["--ip", ip]
    if publish:
        cmd += ["-p", publish]
    cmd += [IMAGE, *args]
    docker(*cmd)


def container_ip(name: str, net: str) -> str:
    """The address Docker gave a container on one network."""
    out = docker(
        "inspect", "-f",
        "{{(index .NetworkSettings.Networks \"" + net + "\").IPAddress}}", name,
    ).stdout.strip()
    if not out:
        raise RuntimeError(f"{name} has no address on {net}")
    return out


def cleanup_docker() -> None:
    for name in CONTAINERS:
        docker("rm", "-f", name, check=False)
    CONTAINERS.clear()
    for net in NETWORKS:
        docker("network", "rm", net, check=False)
    NETWORKS.clear()


def serve(name: str, variant: str, labels: str) -> str:
    """Start one recipe and the proxy shim in front of it. Returns a base URL."""
    port, shim_port = free_port(), free_port()
    proc = None
    if variant == "bash":
        proc = start_recipe(name, port)
    else:
        start_container(
            f"recipe-{name}-{RUN_ID}", "pwsh-recipe", f"/blocks/{name}.ps1",
            publish=f"127.0.0.1:{port}:80",
        )
    require_listening(f"{name} {variant}", port, proc, name if variant == "bash" else "")
    require_listening(f"shim for {name}", shim_port, start_shim(shim_port, str(port), labels))

    base = f"http://127.0.0.1:{shim_port}"
    # A published container port accepts connections before the process
    # inside is listening, so a TCP probe reports ready too early. Wait for
    # a real HTTP response instead. Any status counts, including 404.
    if not wait_for_http(base):
        raise RuntimeError(f"{name} {variant} never answered an HTTP request")
    return base


def check_aws(variant: str) -> None:
    labels = '{"AWS_PROFILE":"stub-profile","AWS_DEFAULT_REGION":"eu-west-2"}'
    base = serve("aws", variant, labels)

    # IMDSv2 must return an opaque token, not the credentials document. A
    # client that validates the token breaks on the latter.
    status, _, body = http(f"{base}/latest/api/token", method="PUT")
    ok = status == 200 and body.strip() != "" and not body.lstrip().startswith("{")
    record(f"aws/{variant} imdsv2 token is opaque", ok, f"{status} {body[:40]!r}")

    # The listing must return a role name, not a JSON blob to be URL-encoded
    # into the next request path.
    status, _, body = http(f"{base}/latest/meta-data/iam/security-credentials/", labels=labels)
    ok = status == 200 and body.strip() != "" and not body.lstrip().startswith("{")
    record(f"aws/{variant} role listing is a name", ok, f"{status} {body[:40]!r}")

    status, _, body = http(f"{base}/latest/meta-data/placement/region", labels=labels)
    record(f"aws/{variant} region honours the label", body.strip() == "eu-west-2", f"{status} {body[:30]!r}")

    ok, detail = run_client("aws.py", [base], env_with_stubs())
    record(f"aws/{variant} botocore resolves credentials", ok, detail)

    # The stub aws echoes the profile it was called with, and env_with_stubs
    # drops any real AWS_PROFILE, so a recipe that ignores the label returns
    # ASIASTUB-profile-none here.
    record(f"aws/{variant} credentials come from the labelled profile",
           ok and "ASIASTUB-profile-stub-profile" in detail, detail)


def check_gcp(variant: str) -> None:
    # One constant for the label and for what both clients expect back, so the
    # two cannot drift apart and stop testing anything.
    sa = "stub-sa@stub-project.iam.gserviceaccount.com"
    labels = f'{{"GCP_SERVICE_ACCOUNT":"{sa}"}}'
    base = serve("gcp", variant, labels)
    host = base.replace("http://", "")

    # Detection depends on this header, and an unrouted path must carry it too.
    status, headers, _ = http(f"{base}/computeMetadata/v1/instance/zone", labels=labels)
    flavor = headers.get("Metadata-Flavor")
    record(f"gcp/{variant} 404 still sends Metadata-Flavor", status == 404 and flavor == "Google", f"{status} {flavor}")

    # The stub gcloud mints the token for whatever it was asked to
    # impersonate, so this fails if the label never reaches the CLI.
    status, _, body = http(f"{base}/computeMetadata/v1/instance/service-accounts/default/token",
                           labels=labels)
    record(f"gcp/{variant} token is minted for the labelled account",
           f"ya29.STUB-sa-{sa}" in body, f"{status} {body[:80]!r}")

    env = env_with_stubs({
        "GCE_METADATA_HOST": host,
        "GCE_METADATA_IP": host,
        "EXPECT_SA_EMAIL": sa,
    })
    ok, detail = run_client("gcp.py", [], env)
    record(f"gcp/{variant} google-auth resolves credentials", ok, detail)

    # The stub gcloud's `config get-value account` fallback is deliberately a
    # different address, so a recipe that ignores the label reports that one.
    record(f"gcp/{variant} email comes from the label, not the gcloud fallback",
           ok and f"email={sa}" in detail, detail)

    # The Go client asks for the email path directly rather than recursively,
    # so it fails on recipes that only implement the Python client's route.
    proc = subprocess.run(
        ["go", "run", "."], cwd=CLIENTS / "gogcp", env=env,
        capture_output=True, text=True, timeout=180,
    )
    record(f"gcp/{variant} Go client resolves credentials", proc.returncode == 0,
           result_line(proc.stdout + proc.stderr))


def check_azure(variant: str) -> None:
    labels = '{"AZURE_CLIENT_ID":"stub-client-id"}'
    base = serve("azure", variant, labels)
    env = env_with_stubs({"AZURE_POD_IDENTITY_AUTHORITY_HOST": base})
    ok, detail = run_client("azure_client.py", ["https://vault.azure.net"], env)
    record(f"azure/{variant} resource and client id reach the CLI", ok, detail)


def check_multi(variant: str) -> None:
    port = free_port()
    proc = None
    if variant == "bash":
        proc = start_recipe("multi", port)
    else:
        start_container(f"recipe-multi-{RUN_ID}", "pwsh-recipe", "/blocks/multi.ps1",
                        publish=f"127.0.0.1:{port}:80")
    require_listening(f"multi {variant}", port, proc, "multi" if variant == "bash" else "")

    # Two shims, one per label set, so one recipe is driven as both providers.
    aws_shim, azure_shim = free_port(), free_port()
    require_listening("multi aws shim", aws_shim, start_shim(
        aws_shim, str(port),
        '{"CLOUD_PROVIDER":"aws","AWS_PROFILE":"p","AWS_DEFAULT_REGION":"eu-west-2"}'))
    require_listening("multi azure shim", azure_shim, start_shim(
        azure_shim, str(port),
        '{"CLOUD_PROVIDER":"azure","AZURE_CLIENT_ID":"stub-client-id"}'))
    aws_base, azure_base = f"http://127.0.0.1:{aws_shim}", f"http://127.0.0.1:{azure_shim}"
    if not wait_for_http(aws_base):
        raise RuntimeError(f"multi {variant} never answered an HTTP request")

    ok, detail = run_client("aws.py", [aws_base], env_with_stubs())
    record(f"multi/{variant} routes aws by label", ok, detail)

    env = env_with_stubs({"AZURE_POD_IDENTITY_AUTHORITY_HOST": azure_base})
    ok, detail = run_client("azure_client.py", ["https://vault.azure.net"], env)
    record(f"multi/{variant} routes azure by label", ok, detail)

    # The two paths above are disjoint, so both succeed whether or not the
    # recipe reads CLOUD_PROVIDER at all. Only a refusal proves the gate is
    # there: each provider's path must 404 under the other's label.
    status, _, body = http(f"{azure_base}/latest/meta-data/iam/security-credentials/")
    record(f"multi/{variant} azure label refuses the aws path", status == 404,
           f"{status} {body[:30]!r}")

    status, _, body = http(
        f"{aws_base}/metadata/identity/oauth2/token?resource=https://vault.azure.net")
    record(f"multi/{variant} aws label refuses the azure path", status == 404,
           f"{status} {body[:30]!r}")

    # The region branch has no provider gate, so this only asserts the label.
    status, _, body = http(f"{aws_base}/latest/meta-data/placement/region")
    record(f"multi/{variant} region honours the label", body.strip() == "eu-west-2",
           f"{status} {body[:30]!r}")


def check_networked(name: str, variant: str, labels: str, client: str,
                    client_args: list[str], subnet: str = "", server_ip: str = "",
                    add_host_name: str = "") -> tuple[bool, str]:
    """Alibaba and Tencent hardcode their metadata endpoint, so the client has
    to meet the recipe at that exact address on a Docker network.

    Alibaba hardcodes an IP, so that network needs a fixed subnet. Tencent
    hardcodes a DNS name, so Docker picks its subnet and the name is mapped to
    whatever address the shim ends up with. Asking for a subnet we do not need
    only risks colliding with an existing network on the host.
    """
    net = f"recipe-net-{name}-{RUN_ID}"
    # Registered before it exists, so an interrupted run still removes it.
    # A leaked container from an earlier run keeps the old network alive and
    # makes both the remove and the create below fail, and every later run
    # then fails with a message that reads like a broken recipe.
    recipe_name, shim_name = f"recipe-{name}-{RUN_ID}", f"shim-{name}-{RUN_ID}"
    NETWORKS.append(net)
    docker("rm", "-f", recipe_name, shim_name, check=False)
    docker("network", "rm", net, check=False)
    docker("network", "create", *(["--subnet", subnet] if subnet else []), net)

    role = "bash-recipe" if variant == "bash" else "pwsh-recipe"
    args = (f"/blocks/{name}.sh", "80") if variant == "bash" else (f"/blocks/{name}.ps1",)
    recipe_ip = server_ip.rsplit(".", 1)[0] + ".10" if server_ip else ""
    start_container(recipe_name, role, *args, net=net, ip=recipe_ip)
    recipe_ip = recipe_ip or container_ip(recipe_name, net)

    # The shim sits on the address the SDK insists on talking to.
    start_container(shim_name, "shim", "80", f"{recipe_ip}:80", SHIM_HOST, labels,
                    net=net, ip=server_ip)
    shim_ip = server_ip or container_ip(shim_name, net)
    time.sleep(8)

    cmd = ["run", "--rm", "--network", net]
    if add_host_name:
        cmd += ["--add-host", f"{add_host_name}:{shim_ip}"]
    cmd += [IMAGE, "client", client, *client_args]
    proc = subprocess.run(["docker", *cmd], capture_output=True, text=True, timeout=180)
    ok, detail = proc.returncode == 0, result_line(proc.stdout + proc.stderr)
    record(f"{name}/{variant} SDK resolves credentials", ok, detail)
    return ok, detail


def check_alibaba(variant: str) -> None:
    arn = "acs:ram::1:role/r"
    # The Alibaba SDK dials 100.100.100.200 directly, so this network has to
    # carry that address.
    ok, detail = check_networked(
        "alibaba", variant,
        f'{{"ALIBABA_ROLE":"stub-ram-role","ALIBABA_ROLE_ARN":"{arn}"}}',
        "alibaba.py", ["stub-ram-role"],
        subnet="100.100.100.0/24", server_ip="100.100.100.200",
    )
    # ALIBABA_ROLE is covered by the check above, because the client asks for
    # that exact role name and the listing has to return it. ALIBABA_ROLE_ARN
    # reaches nothing but the CLI, so only the echoed key id proves it arrived.
    record(f"alibaba/{variant} credentials come from the labelled role arn",
           ok and f"STS.STUB-arn-{arn}" in detail, detail)


def check_tencent(variant: str) -> None:
    role = "stub-cam-role"
    # The Tencent SDK dials a DNS name, so Docker picks the subnet and the name
    # is mapped to whatever the shim gets. The old fixed 172.31.240.0/24 sat
    # inside Docker's default pool and could collide with an existing network.
    ok, detail = check_networked(
        "tencent", variant,
        f'{{"TENCENT_ROLE":"{role}"}}',
        "tencent.py", [], add_host_name="metadata.tencentyun.com",
    )
    # The listing and the credentials path use the same variable, so they
    # agree whatever the label says. This adds that the label is what the
    # recipe built the role arn from.
    record(f"tencent/{variant} the assumed role comes from the label",
           ok and f"AKIDSTUB-role-{role}" in detail, detail)


CHECKS = {
    "aws": check_aws,
    "gcp": check_gcp,
    "azure": check_azure,
    "multi": check_multi,
    "alibaba": check_alibaba,
    "tencent": check_tencent,
}


def on_signal(signum: int, _frame) -> None:
    """CI cancels a job with SIGTERM, and so does every `timeout`. Without
    this the run leaks its containers, networks and listeners, and the leak
    turns the next run into a false pass or a run of identical failures."""
    signal.signal(signum, signal.SIG_DFL)  # a second signal kills outright
    print(f"\ninterrupted by {signal.Signals(signum).name}, cleaning up", file=sys.stderr)
    stop_all()
    cleanup_docker()
    sys.exit(128 + signum)


def main() -> int:
    only = sys.argv[1:] or list(CHECKS)
    for name in only:
        if name not in CHECKS:
            print(f"unknown recipe: {name}", file=sys.stderr)
            return 2

    for variant in ("bash", "powershell"):
        for name in only:
            print(f"\n{name} ({variant})")
            try:
                CHECKS[name](variant)
            except Exception as exc:  # noqa: BLE001 - a broken recipe is a result
                record(f"{name}/{variant} harness", False, f"{type(exc).__name__}: {exc}")
            finally:
                stop_all()
                cleanup_docker()

    failed = [name for name, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    if failed:
        print("\nfailed:")
        for name in failed:
            print(f"  {name}")
        return 1
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    try:
        sys.exit(main())
    finally:
        stop_all()
        cleanup_docker()
