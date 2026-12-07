#!/usr/bin/env bash
# Install Trivy (D34) from its GitHub release into ~/.local/bin, only if the tarball's sha256 equals versions.env
# TRIVY_SHA256 (recorded in the repo, not read from the release at install time). Does nothing when that version is
# already installed. CI runs this before scripts/scan_images.py; the laptop has had Trivy 0.76.2 since Project 4.
#
# Usage: ./scripts/install-trivy.sh
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source versions.env

BIN="$HOME/.local/bin"
if [[ -x $BIN/trivy ]] && "$BIN/trivy" --version 2>/dev/null | grep -qx "Version: $TRIVY_VERSION"; then
  echo "OK   trivy $TRIVY_VERSION already in $BIN"
  exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tarball="trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz"
curl -fsSL --retry 3 -o "$work/$tarball" "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/${tarball}"
echo "$TRIVY_SHA256  $work/$tarball" | sha256sum --check --quiet
tar -xzf "$work/$tarball" -C "$work" trivy
mkdir -p "$BIN"
install -m 0755 "$work/trivy" "$BIN/trivy"
echo "OK   installed trivy $TRIVY_VERSION into $BIN (sha256 ${TRIVY_SHA256:0:12}… matched)"
