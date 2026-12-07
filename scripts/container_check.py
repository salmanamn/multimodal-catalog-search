"""Check the lab's containers as Docker runs them (D33, D38), not as the files describe them: the evidence that the
API, the gateway and both ingest steps are hardened.

uv run python scripts/container_check.py [--evidence FILE]

Needs `docker compose up -d` (qdrant, api, gateway running and healthy). Each ingest service is started once,
detached, with a sleep instead of its command, inspected, probed and removed. For every container, from `docker
inspect`: a non-root user, a read-only root filesystem, every capability dropped, no-new-privileges, memory and
process limits, /tmp as a tmpfs, the networks of D38 (the API on `backend` only, the gateway on `edge` + `backend`,
the indexer on `backend`, the embedder on none) and no port except the gateway's, on 127.0.0.1. From inside (python
scripts/probe_container.py, or sh in the gateway): the uid, nothing writable but /tmp, no way to the internet (the
gateway excepted: `edge` must route to publish its port), Qdrant reachable only where it should be, no pip or uv.
"""

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

PROJECT = "catalog-lab"
QDRANT = "http://qdrant:6333"
SLEEP = ["python", "-c", "import time; time.sleep(120)"]


@dataclass(frozen=True)
class Expect:
    service: str
    networks: frozenset[str]  # compose network names; empty = network_mode none
    published: bool = False
    healthy: bool = False
    qdrant: bool | None = None  # None: not probed with python (the gateway)
    internet: bool = False
    tools: list[str] = field(default_factory=list)


EXPECT = [
    Expect("api", frozenset({"backend"}), healthy=True, qdrant=True),
    Expect("gateway", frozenset({"edge", "backend"}), published=True, healthy=True, internet=True),
    Expect("ingest-embed", frozenset(), qdrant=False),
    Expect("ingest-index", frozenset({"backend"}), qdrant=True),
]
RUNNING = {"api": "catalog-api", "gateway": "catalog-gateway"}


def non_root(user: str) -> bool:
    name = user.split(":", 1)[0]
    return name not in ("", "0", "root")


def inspect_checks(expect: Expect, info: dict) -> list[tuple[bool, str]]:
    """What `docker inspect` says about one container."""
    name = expect.service
    config, host = info["Config"], info["HostConfig"]
    networks = {n.removeprefix(f"{PROJECT}_") for n in (info["NetworkSettings"]["Networks"] or {})} - {"none"}
    if host.get("NetworkMode") == "none":
        networks = set()
    bindings = [b for ports in (host.get("PortBindings") or {}).values() for b in (ports or [])]
    checks = [
        (non_root(config.get("User") or ""), f"{name}: user {config.get('User') or 'root (none set)'}"),
        (host.get("ReadonlyRootfs") is True, f"{name}: read-only root filesystem: {host.get('ReadonlyRootfs')}"),
        ("ALL" in (host.get("CapDrop") or []), f"{name}: capabilities dropped: {host.get('CapDrop')}"),
        (
            "no-new-privileges:true" in (host.get("SecurityOpt") or []),
            f"{name}: security options: {host.get('SecurityOpt')}",
        ),
        ((host.get("Memory") or 0) > 0, f"{name}: memory limit {(host.get('Memory') or 0) // 2**20} MiB"),
        ((host.get("PidsLimit") or 0) > 0, f"{name}: process limit {host.get('PidsLimit')}"),
        ("/tmp" in (host.get("Tmpfs") or {}), f"{name}: tmpfs {host.get('Tmpfs')}"),  # noqa: S108 checked, not used
        (
            networks == set(expect.networks),
            f"{name}: networks {sorted(networks) or ['none']} (expected {sorted(expect.networks) or ['none']})",
        ),
    ]
    if expect.published:
        loopback = bool(bindings) and all(b.get("HostIp") == "127.0.0.1" for b in bindings)
        shown = [f"{b.get('HostIp')}:{b.get('HostPort')}" for b in bindings]
        checks.append((loopback, f"{name}: published on {shown} (127.0.0.1 only)"))
    else:
        checks.append((not bindings, f"{name}: no published port" if not bindings else f"{name}: published {bindings}"))
    if expect.healthy:
        status = (info["State"].get("Health") or {}).get("Status", "no healthcheck")
        checks.append((status == "healthy", f"{name}: health {status}"))
    return checks


def probe_checks(expect: Expect, probe: dict) -> list[tuple[bool, str]]:
    """What scripts/probe_container.py found inside one container."""
    name = expect.service
    return [
        (probe["uid"] != 0, f"{name}: runs as uid {probe['uid']}, gid {probe['gid']}"),
        (not probe["root_writable"] and not probe["app_writable"], f"{name}: / and /app not writable"),
        (probe["tmp_writable"], f"{name}: /tmp writable (tmpfs)"),
        (probe["internet"] is expect.internet, f"{name}: internet reachable: {probe['internet']}"),
        (probe["qdrant"] is expect.qdrant, f"{name}: Qdrant reachable: {probe['qdrant']}"),
        (probe["installers"] == expect.tools, f"{name}: package installers on PATH: {probe['installers'] or 'none'}"),
    ]


def gateway_checks(output: str) -> list[tuple[bool, str]]:
    """The gateway image has sh but no python: `id -u` and two write attempts (see GATEWAY_PROBE)."""
    lines = output.split()
    uid = int(lines[0]) if lines and lines[0].isdigit() else 0
    return [
        (uid != 0, f"gateway: runs as uid {uid}"),
        ("etc-read-only" in lines, "gateway: /etc/nginx not writable"),
        ("tmp-writable" in lines, "gateway: /tmp writable (tmpfs; the rendered config lives there)"),
    ]


GATEWAY_PROBE = (
    "id -u; if touch /etc/nginx/probe 2>/dev/null; then echo etc-writable; else echo etc-read-only; fi; "
    "if touch /tmp/probe 2>/dev/null; then echo tmp-writable; rm -f /tmp/probe; fi"
)


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout


def inspect(container: str) -> dict:
    return json.loads(docker("inspect", container))[0]


def probe_python(container: str, qdrant: bool) -> dict:
    command = ["exec", container, "python", "scripts/probe_container.py"]
    return json.loads(docker(*command, *(["--qdrant", QDRANT] if qdrant else [])))


def check_running(expect: Expect) -> list[tuple[bool, str]]:
    container = RUNNING[expect.service]
    checks = inspect_checks(expect, inspect(container))
    if expect.service == "gateway":
        return checks + gateway_checks(docker("exec", container, "sh", "-c", GATEWAY_PROBE))
    return checks + probe_checks(expect, probe_python(container, qdrant=True))


def check_one_shot(expect: Expect) -> list[tuple[bool, str]]:
    """Start the ingest service with a sleep, look at it, remove it."""
    container = f"catalog-probe-{expect.service}"
    subprocess.run(["docker", "rm", "-f", container], check=False, capture_output=True)
    compose = ["compose", "--profile", "ingest", "run", "--detach", "--no-deps", "--name", container]
    docker(*compose, expect.service, *SLEEP)
    try:
        return inspect_checks(expect, inspect(container)) + probe_checks(
            expect, probe_python(container, qdrant=expect.qdrant is not None)
        )
    finally:
        subprocess.run(["docker", "rm", "-f", container], check=False, capture_output=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--evidence", type=Path, help="write the report to this file too")
    args = parser.parse_args()
    checks: list[tuple[bool, str]] = []
    try:
        internal = json.loads(docker("network", "inspect", f"{PROJECT}_backend", "--format", "{{json .Internal}}"))
        checks.append((internal is True, f"network backend: internal (no route out): {internal}"))
        for expect in EXPECT:
            checks += check_running(expect) if expect.service in RUNNING else check_one_shot(expect)
    except subprocess.CalledProcessError as error:
        print(f"FAIL docker {' '.join(error.cmd[1:4])}: {error.stderr.strip()[:300]} (is the lab up?)")
        return 1
    failed = sum(not ok for ok, _ in checks)
    lines = ["# Containers (scripts/container_check.py)"]
    lines += [f"{'OK  ' if ok else 'FAIL'} {text}" for ok, text in checks]
    lines.append(f"CONTAINERS {'PASSED' if not failed else 'FAILED'}: {len(checks) - failed}/{len(checks)}")
    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
