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

# Ports are fixed per provider so a failure is easy to reproduce by hand.
PORTS = {"aws": 19101, "azure": 19102, "gcp": 19103, "multi": 19104}
SHIM_PORTS = {k: v + 50 for k, v in PORTS.items()}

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
    proc = subprocess.Popen(
        ["bash", str(BLOCKS / f"{name}.sh"), str(port)],
        env=env_with_stubs(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    procs.append(proc)
    return proc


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
    procs.clear()
    # socat is exec'd by the recipe, so it can outlive the shell we spawned.
    subprocess.run(["pkill", "-f", "TCP-LISTEN:191"], check=False)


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
    CONTAINERS.append(name)


def cleanup_docker() -> None:
    for name in CONTAINERS:
        docker("rm", "-f", name, check=False)
    CONTAINERS.clear()
    for net in NETWORKS:
        docker("network", "rm", net, check=False)
    NETWORKS.clear()


def serve(name: str, variant: str, labels: str) -> str:
    """Start one recipe and the proxy shim in front of it. Returns a base URL."""
    port, shim_port = PORTS[name], SHIM_PORTS[name]
    if variant == "bash":
        start_recipe(name, port)
    else:
        start_container(
            f"recipe-{name}", "pwsh-recipe", f"/blocks/{name}.ps1",
            publish=f"127.0.0.1:{port}:80",
        )
    if not wait_for_port(port):
        raise RuntimeError(f"{name} {variant} never listened on {port}")
    start_shim(shim_port, str(port), labels)
    if not wait_for_port(shim_port):
        raise RuntimeError(f"shim for {name} never listened on {shim_port}")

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


def check_gcp(variant: str) -> None:
    labels = '{"GCP_SERVICE_ACCOUNT":"stub-sa@stub-project.iam.gserviceaccount.com"}'
    base = serve("gcp", variant, labels)
    host = base.replace("http://", "")

    # Detection depends on this header, and an unrouted path must carry it too.
    status, headers, _ = http(f"{base}/computeMetadata/v1/instance/zone", labels=labels)
    flavor = headers.get("Metadata-Flavor")
    record(f"gcp/{variant} 404 still sends Metadata-Flavor", status == 404 and flavor == "Google", f"{status} {flavor}")

    env = env_with_stubs({"GCE_METADATA_HOST": host, "GCE_METADATA_IP": host})
    ok, detail = run_client("gcp.py", [], env)
    record(f"gcp/{variant} google-auth resolves credentials", ok, detail)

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
    port = PORTS["multi"]
    if variant == "bash":
        start_recipe("multi", port)
    else:
        start_container("recipe-multi", "pwsh-recipe", "/blocks/multi.ps1",
                        publish=f"127.0.0.1:{port}:80")
    if not wait_for_port(port):
        raise RuntimeError(f"multi {variant} never listened on {port}")

    aws_shim, azure_shim = SHIM_PORTS["multi"], SHIM_PORTS["multi"] + 1
    start_shim(aws_shim, str(port), '{"CLOUD_PROVIDER":"aws","AWS_PROFILE":"p","AWS_DEFAULT_REGION":"eu-west-2"}')
    start_shim(azure_shim, str(port), '{"CLOUD_PROVIDER":"azure","AZURE_CLIENT_ID":"stub-client-id"}')
    wait_for_port(aws_shim)
    wait_for_port(azure_shim)
    if not wait_for_http(f"http://127.0.0.1:{aws_shim}"):
        raise RuntimeError(f"multi {variant} never answered an HTTP request")

    ok, detail = run_client("aws.py", [f"http://127.0.0.1:{aws_shim}"], env_with_stubs())
    record(f"multi/{variant} routes aws by label", ok, detail)

    env = env_with_stubs({"AZURE_POD_IDENTITY_AUTHORITY_HOST": f"http://127.0.0.1:{azure_shim}"})
    ok, detail = run_client("azure_client.py", ["https://vault.azure.net"], env)
    record(f"multi/{variant} routes azure by label", ok, detail)


def check_networked(name: str, variant: str, subnet: str, server_ip: str,
                    labels: str, client: str, client_args: list[str],
                    add_host: str = "") -> None:
    """Alibaba and Tencent hardcode their metadata endpoint, so the client has
    to meet the recipe at that exact address on a Docker network."""
    net = f"recipe-net-{name}"
    docker("network", "rm", net, check=False)
    docker("network", "create", "--subnet", subnet, net)
    NETWORKS.append(net)

    recipe_ip = server_ip.rsplit(".", 1)[0] + ".10"
    role = "bash-recipe" if variant == "bash" else "pwsh-recipe"
    args = (f"/blocks/{name}.sh", "80") if variant == "bash" else (f"/blocks/{name}.ps1",)
    start_container(f"recipe-{name}", role, *args, net=net, ip=recipe_ip)

    # The shim sits on the address the SDK insists on talking to.
    start_container(f"shim-{name}", "shim", "80", f"{recipe_ip}:80", SHIM_HOST, labels,
                    net=net, ip=server_ip)
    time.sleep(8)

    cmd = ["run", "--rm", "--network", net]
    if add_host:
        cmd += ["--add-host", add_host]
    cmd += [IMAGE, "client", client, *client_args]
    proc = subprocess.run(["docker", *cmd], capture_output=True, text=True, timeout=180)
    record(f"{name}/{variant} SDK resolves credentials", proc.returncode == 0,
           result_line(proc.stdout + proc.stderr))


def check_alibaba(variant: str) -> None:
    check_networked(
        "alibaba", variant, "100.100.100.0/24", "100.100.100.200",
        '{"ALIBABA_ROLE":"stub-ram-role","ALIBABA_ROLE_ARN":"acs:ram::1:role/r"}',
        "alibaba.py", ["stub-ram-role"],
    )


def check_tencent(variant: str) -> None:
    check_networked(
        "tencent", variant, "172.31.240.0/24", "172.31.240.23",
        '{"TENCENT_ROLE":"stub-cam-role"}',
        "tencent.py", [], add_host="metadata.tencentyun.com:172.31.240.23",
    )


CHECKS = {
    "aws": check_aws,
    "gcp": check_gcp,
    "azure": check_azure,
    "multi": check_multi,
    "alibaba": check_alibaba,
    "tencent": check_tencent,
}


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
    try:
        sys.exit(main())
    finally:
        stop_all()
        cleanup_docker()
