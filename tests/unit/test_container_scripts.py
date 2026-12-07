"""The M5 scripts' logic on made-up Docker and Trivy output (D33, D34): container_check, probe_container,
scan_images, build_image; and api_smoke through a gateway. The real runs are the laptop's evidence and CI's
`containers` job."""

import api_smoke
import build_image
import container_check
import httpx2
import probe_container
import pytest
import scan_images

from catalog import manifest

API = next(e for e in container_check.EXPECT if e.service == "api")
GATEWAY = next(e for e in container_check.EXPECT if e.service == "gateway")
EMBED = next(e for e in container_check.EXPECT if e.service == "ingest-embed")
INDEXER = next(e for e in container_check.EXPECT if e.service == "ingest-index")


def inspected(networks=("backend",), ports=None, user="10001:10001", mode="catalog-lab_backend") -> dict:
    """Shaped like `docker inspect` for a container compose started from this repo."""
    return {
        "Config": {"User": user},
        "HostConfig": {
            "ReadonlyRootfs": True,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges:true"],
            "Memory": 3 * 2**30,
            "PidsLimit": 256,
            "Tmpfs": {"/tmp": "size=64m"},
            "PortBindings": ports or {},
            "NetworkMode": mode,
        },
        "NetworkSettings": {"Networks": {f"catalog-lab_{n}": {} for n in networks}},
        "State": {"Health": {"Status": "healthy"}},
    }


def failed(checks) -> list[str]:
    return [text for ok, text in checks if not ok]


def test_a_hardened_api_container_passes():
    assert failed(container_check.inspect_checks(API, inspected())) == []


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("Config", "User"), "", "api: user root (none set)"),
        (("Config", "User"), "0:0", "api: user 0:0"),
        (("Config", "User"), "root", "api: user root"),
        (("HostConfig", "ReadonlyRootfs"), False, "api: read-only root filesystem: False"),
        (("HostConfig", "CapDrop"), ["NET_RAW"], "api: capabilities dropped: ['NET_RAW']"),
        (("HostConfig", "SecurityOpt"), [], "api: security options: []"),
        (("HostConfig", "Memory"), 0, "api: memory limit 0 MiB"),
        (("HostConfig", "PidsLimit"), None, "api: process limit None"),
        (("HostConfig", "Tmpfs"), None, "api: tmpfs None"),
        (("State", "Health"), {"Status": "starting"}, "api: health starting"),
    ],
)
def test_each_missing_property_fails(path, value, message):
    info = inspected()
    info[path[0]][path[1]] = value
    assert failed(container_check.inspect_checks(API, info)) == [message]


def test_the_api_on_another_network_or_published_fails():
    assert failed(container_check.inspect_checks(API, inspected(networks=("backend", "edge")))) == [
        "api: networks ['backend', 'edge'] (expected ['backend'])"
    ]
    ports = {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8000"}]}
    [problem] = failed(container_check.inspect_checks(API, inspected(ports=ports)))
    assert problem.startswith("api: published")


def test_the_gateway_is_published_on_loopback_only():
    loopback = {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}]}
    info = inspected(networks=("edge", "backend"), ports=loopback, user="101")
    assert failed(container_check.inspect_checks(GATEWAY, info)) == []
    everywhere = {"8080/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}]}  # noqa: S104 the case being refused
    info = inspected(networks=("edge", "backend"), ports=everywhere, user="101")
    assert failed(container_check.inspect_checks(GATEWAY, info)) == [
        "gateway: published on ['0.0.0.0:8080'] (127.0.0.1 only)"
    ]


def test_the_embedder_has_no_network():
    info = inspected(networks=("none",), mode="none")
    assert failed(container_check.inspect_checks(EMBED, info)) == []
    assert failed(container_check.inspect_checks(EMBED, inspected())) == [
        "ingest-embed: networks ['backend'] (expected ['none'])"
    ]


def probe(**changes) -> dict:
    found = {
        "uid": 10001,
        "gid": 10001,
        "root_writable": False,
        "app_writable": False,
        "tmp_writable": True,
        "internet": False,
        "qdrant": True,
        "installers": [],
    }
    return {**found, **changes}


def test_probes_that_pass():
    assert failed(container_check.probe_checks(API, probe())) == []
    assert failed(container_check.probe_checks(INDEXER, probe())) == []
    assert failed(container_check.probe_checks(EMBED, probe(qdrant=False))) == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"uid": 0}, "api: runs as uid 0, gid 10001"),
        ({"app_writable": True}, "api: / and /app not writable"),
        ({"tmp_writable": False}, "api: /tmp writable (tmpfs)"),
        ({"internet": True}, "api: internet reachable: True"),
        ({"qdrant": False}, "api: Qdrant reachable: False"),
        ({"installers": ["pip"]}, "api: package installers on PATH: ['pip']"),
    ],
)
def test_each_probe_finding_fails(changes, message):
    assert failed(container_check.probe_checks(API, probe(**changes))) == [message]


def test_the_embedder_must_not_reach_qdrant():
    assert failed(container_check.probe_checks(EMBED, probe(qdrant=True))) == ["ingest-embed: Qdrant reachable: True"]


def test_the_gateway_probe():
    assert failed(container_check.gateway_checks("101\netc-read-only\ntmp-writable\n")) == []
    assert failed(container_check.gateway_checks("0\netc-writable\n")) == [
        "gateway: runs as uid 0",
        "gateway: /etc/nginx not writable",
        "gateway: /tmp writable (tmpfs; the rendered config lives there)",
    ]


def test_probe_container_on_this_machine(tmp_path):
    found = probe_container.probe(qdrant=None)
    assert set(found) == {
        "uid",
        "gid",
        "root_writable",
        "app_writable",
        "tmp_writable",
        "internet",
        "qdrant",
        "installers",
    }
    assert found["qdrant"] is None and found["tmp_writable"] is True
    assert probe_container.can_write(str(tmp_path)) is True
    assert probe_container.can_write(str(tmp_path / "missing")) is False
    assert probe_container.can_connect(("127.0.0.1", 9), timeout=1) is False  # discard port: nothing listens


# --- scan_images (D34) ----------------------------------------------------------------------------------------------


def trivy_report(*vulnerabilities) -> dict:
    return {
        "Metadata": {"OS": {"Family": "debian", "Name": "13.2"}},
        "Results": [
            {"Target": "debian", "Vulnerabilities": list(vulnerabilities)},
            {"Target": "python-pkg", "Vulnerabilities": None},
        ],
    }


def vuln(vid, package, severity, fixed=""):
    return {
        "VulnerabilityID": vid,
        "PkgName": package,
        "InstalledVersion": "1.0",
        "FixedVersion": fixed,
        "Severity": severity,
    }


def test_unfixed_findings_are_reported_not_gated():
    passed, lines = scan_images.summary(
        "catalog-api:local",
        trivy_report(
            vuln("CVE-1", "libc6", "HIGH"), vuln("CVE-2", "zlib1g", "CRITICAL"), vuln("CVE-3", "x", "LOW", "2")
        ),
    )
    assert passed
    assert lines[1] == "os: debian 13.2; findings: 3"
    assert "CRITICAL 0 with a fix / 1 without, HIGH 0 with a fix / 1 without" in lines[2]
    assert lines[-1] == "OK   catalog-api:local: 0 HIGH/CRITICAL with a fix (2 HIGH/CRITICAL without a fix, reported)"


def test_a_fixable_high_or_critical_fails_and_is_listed():
    passed, lines = scan_images.summary(
        "img",
        trivy_report(
            vuln("CVE-9", "openssl", "HIGH", "3.5.1"),
            vuln("CVE-8", "pillow", "CRITICAL", "13.0.1"),
            vuln("CVE-7", "y", "MEDIUM", "2"),
        ),
    )
    assert not passed
    assert [line for line in lines if line.startswith("FAIL")] == [
        "FAIL CRITICAL CVE-8 pillow 1.0 -> 13.0.1",
        "FAIL HIGH CVE-9 openssl 1.0 -> 3.5.1",
        "FAIL img: 2 HIGH/CRITICAL with a fix (0 HIGH/CRITICAL without a fix, reported)",
    ]


def test_scan_report_has_no_at_sign():
    _, lines = scan_images.summary("img(at)x", trivy_report(vuln("CVE-1", "@scope/pkg", "HIGH", "2")))
    assert "@" not in "\n".join(lines)


def test_an_empty_report_passes():
    assert scan_images.summary("img", {"Results": None})[0] is True


# --- build_image (D32) ----------------------------------------------------------------------------------------------


def test_the_build_command_names_the_target_the_model_context_and_the_tags():
    command = build_image.build_command("data/models/x--y/abc", ["catalog-api:0.5.0", "catalog-api:local"], "f00")
    assert command[:4] == ["docker", "build", "--target", "api"]
    assert ["--build-context", "model=data/models/x--y/abc"] == command[4:6]
    assert "MODEL_PATH=data/models/x--y/abc" in command and "GIT_REVISION=f00" in command
    assert command[-1] == "." and command.count("--tag") == 2


def test_the_image_summary_is_clean_evidence():
    pinned = manifest.load("siglip2-b16-256")
    info = {
        "Id": "sha256:" + "ab" * 32,
        "Size": 3_400_000_000,
        "Config": {
            "User": "10001:10001",
            "Cmd": ["uvicorn", "--factory", "catalog.api.app:create_app_from_env"],
            "Env": ["HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1"],
            "Labels": {"org.opencontainers.image.revision": "f00"},
        },
    }
    history = [
        {"bytes": 1_536_000_000, "created_by": "COPY /app/.venv /app/.venv # buildkit"},
        {"bytes": 1_535_000_000, "created_by": "COPY . /app/data/models/timm--ViT-B-16-SigLIP2-256/fb14 # buildkit"},
        {"bytes": 0, "created_by": "USER 10001:10001"},
        {"bytes": 80_000_000, "created_by": "# debian.sh --arch 'amd64' out/ 'trixie' '@1762300800'"},
    ]
    text = build_image.summary(
        ["catalog-api:0.5.0", "catalog-api:local"], info, history, pinned, "python:3.13@sha256:x"
    )
    assert "@" not in text
    assert "user: 10001:10001\n" in text and "offline: HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1\n" in text
    assert "size: 3.40 GB\n" in text and text.endswith("IMAGE BUILT: catalog-api:0.5.0\n")
    layers = text.split("largest layers:\n")[1].splitlines()[:3]
    assert [line.split()[0] for line in layers] == ["1.54", "1.53", "0.08"]


# --- api_smoke through the gateway (D37) -----------------------------------------------------------------------------


def test_api_smoke_gateway_mode_checks_the_status_endpoint_and_hides_readyz():
    seen = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append((request.method, request.url.path))
        if request.url.path == api_smoke.STATUS:
            return httpx2.Response(200, json={"status": "ok"})
        return httpx2.Response(404, json={"statusCode": 404, "message": "Resource not found."})

    with httpx2.Client(transport=httpx2.MockTransport(answer), base_url="http://gateway") as client:
        checks = api_smoke.health_checks(client, [], gateway=True)
    assert checks == [
        (True, f"GET {api_smoke.STATUS} (the gateway): 200"),
        (True, "GET /readyz through the gateway: 404 (not routed)"),
    ]
    assert ("GET", "/healthz") not in seen


def test_api_smoke_refuses_the_gateway_without_a_key(monkeypatch, capsys):
    monkeypatch.setenv("GATEWAY_KEY_PRIMARY", "short")
    monkeypatch.setattr("sys.argv", ["api_smoke.py", "--gateway"])
    assert api_smoke.main() == 1
    assert "GATEWAY_KEY_PRIMARY is missing or short" in capsys.readouterr().out
