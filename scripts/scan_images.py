"""Scan images for known vulnerabilities with Trivy (D34) and gate on the ones that have a fix.

uv run python scripts/scan_images.py IMAGE [IMAGE ...] [--evidence FILE]

Runs `trivy image --format json --scanners vuln` per image (Trivy versions.env TRIVY_VERSION, on the PATH:
scripts/install-trivy.sh). Per image: counts per severity, split into "a fix exists" and "no fix yet", then every
HIGH or CRITICAL finding that has a fix (id, package, installed, fixed). The gate: no HIGH or CRITICAL finding with
a fix. Unfixed ones are reported and counted, not gated: nothing can be upgraded to remove them. `@` in package
names becomes `(at)`, so the report stays clean evidence (D7).
"""

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import versions

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")
GATED = ("CRITICAL", "HIGH")


def findings(report: dict) -> list[dict]:
    """Every vulnerability in a Trivy JSON report, one dict per (target, id, package)."""
    found = []
    for result in report.get("Results") or []:
        for vulnerability in result.get("Vulnerabilities") or []:
            found.append(
                {
                    "id": vulnerability["VulnerabilityID"],
                    "package": vulnerability["PkgName"],
                    "installed": vulnerability.get("InstalledVersion", ""),
                    "fixed": vulnerability.get("FixedVersion", ""),
                    "severity": vulnerability.get("Severity", "UNKNOWN"),
                }
            )
    return found


def clean(text: str) -> str:
    return text.replace("@", "(at)")


def summary(image: str, report: dict) -> tuple[bool, list[str]]:
    """(passed, report lines) for one image."""
    found = findings(report)
    fixable = Counter(f["severity"] for f in found if f["fixed"])
    unfixed = Counter(f["severity"] for f in found if not f["fixed"])
    os_name = (report.get("Metadata") or {}).get("OS") or {}
    lines = [
        f"## {clean(image)}",
        f"os: {os_name.get('Family', '?')} {os_name.get('Name', '?')}; findings: {len(found)}",
        "severity: " + ", ".join(f"{s} {fixable[s]} with a fix / {unfixed[s]} without" for s in SEVERITIES),
    ]
    blocking = sorted(
        (f for f in found if f["fixed"] and f["severity"] in GATED),
        key=lambda f: (SEVERITIES.index(f["severity"]), f["package"], f["id"]),
    )
    for f in blocking:
        lines.append(
            f"FAIL {f['severity']} {f['id']} {clean(f['package'])} {clean(f['installed'])} -> {clean(f['fixed'])}"
        )
    passed = not blocking
    lines.append(
        f"{'OK  ' if passed else 'FAIL'} {clean(image)}: {len(blocking)} HIGH/CRITICAL with a fix "
        f"({sum(unfixed[s] for s in GATED)} HIGH/CRITICAL without a fix, reported)"
    )
    return passed, lines


def trivy_version() -> str:
    output = subprocess.run(["trivy", "version", "--format", "json"], check=True, capture_output=True, text=True)
    return json.loads(output.stdout).get("Version", "?")


def scan(image: str) -> dict:
    command = ["trivy", "image", "--quiet", "--format", "json", "--scanners", "vuln", "--timeout", "60m", image]
    return json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("images", nargs="+")
    parser.add_argument("--evidence", type=Path, help="write the report to this file too")
    args = parser.parse_args()
    wanted = versions.load()["TRIVY_VERSION"]
    try:
        found = trivy_version()
    except (OSError, subprocess.CalledProcessError):
        print("FAIL trivy is not on the PATH: run ./scripts/install-trivy.sh")
        return 1
    if found != wanted:
        print(f"FAIL trivy {found}, versions.env TRIVY_VERSION says {wanted}: run ./scripts/install-trivy.sh")
        return 1
    lines = ["# Image scan (scripts/scan_images.py)", f"trivy {found}; gate: no HIGH or CRITICAL finding with a fix"]
    results = []
    for image in args.images:
        print(f"scanning {image} (the first run downloads Trivy's database)", flush=True)
        try:
            passed, image_lines = summary(image, scan(image))
        except subprocess.CalledProcessError as error:
            passed, image_lines = False, [f"FAIL {clean(image)}: trivy failed: {clean(error.stderr.strip()[-300:])}"]
        results.append(passed)
        lines += image_lines
    failed = results.count(False)
    lines.append(f"SCAN {'PASSED' if not failed else 'FAILED'}: {len(results) - failed}/{len(results)} images")
    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
