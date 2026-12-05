#!/usr/bin/env bash
# Download the ABO metadata the slice is built from (D4), into data/abo/ (gitignored):
#   archives/abo-listings.tar        product listings, 16 JSON-lines files (≈ 83 MB)
#   images/metadata/images.csv.gz    image id, size and path for every catalog image
#   LICENSE-CC-BY-4.0.txt            the dataset's own licence (D2)
# Bytes are saved as served (no --compressed): scripts/abo.py reads gzip or plain, whichever arrives.
# Resumes partial downloads and retries; a finished file must have the size the server announces (Content-Length),
# else it is downloaded again (M2 hardening); then all are checked against dataset/sources.sha256.
#
# Usage: ./scripts/fetch-abo.sh            download what's missing, then verify against dataset/sources.sha256
#        ./scripts/fetch-abo.sh --record   first run only: write dataset/sources.sha256 from what was downloaded
#        ./scripts/fetch-abo.sh --sizes    compare the local files' sizes with the server's, change nothing
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091 # versions.env holds KEY=VALUE lines (ABO_BASE)
source versions.env

FILES=(archives/abo-listings.tar images/metadata/images.csv.gz LICENSE-CC-BY-4.0.txt)
DEST=data/abo
SUMS=dataset/sources.sha256

# The size the server announces for a file (HEAD, last Content-Length after any redirect); empty if none
remote_size() {
  curl -fsSIL --retry 3 "$ABO_BASE/$1" | tr -d '\r' | awk 'tolower($1) == "content-length:" {size = $2} END {print size}'
}

record=false
case "${1:-}" in
  --record) record=true ;;
  --sizes)
    failed=0
    for file in "${FILES[@]}"; do
      local_size=$(stat -c %s "$DEST/$file" 2>/dev/null || echo missing)
      server_size=$(remote_size "$file" || true)
      if [[ -n $server_size && $local_size == "$server_size" ]]; then
        echo "OK   $file: $local_size bytes, as the server says"
      else
        echo "FAIL $file: local ${local_size}, server ${server_size:-unknown}"
        failed=1
      fi
    done
    exit "$failed"
    ;;
  "") ;;
  *) echo "usage: $0 [--record | --sizes]" >&2; exit 2 ;;
esac

for file in "${FILES[@]}"; do
  mkdir -p "$DEST/$(dirname "$file")"
  if [[ -s $DEST/$file.done ]]; then
    echo "have $file"
    continue
  fi
  echo "get  $file"
  # -C - resumes a partial file; --retry covers timeouts and 5xx; a stalled transfer (< 10 kB/s for 60 s) fails
  # and the loop tries again (resets too). A 404 also gets 5 tries: the URL is checked first (runbook Step 7).
  for attempt in 1 2 3 4 5; do
    if curl -fsSL -C - --retry 5 --speed-limit 10000 --speed-time 60 \
      -o "$DEST/$file" "$ABO_BASE/$file"; then
      server_size=$(remote_size "$file" || true)
      local_size=$(stat -c %s "$DEST/$file")
      if [[ -n $server_size && $local_size == "$server_size" ]]; then
        date -u +%FT%TZ >"$DEST/$file.done"
        break
      fi
      echo "     size $local_size, server says ${server_size:-nothing}: starting this file again"
      rm -f "$DEST/$file"
    fi
    echo "     attempt $attempt failed, retrying in 10 s"
    sleep 10
    if [[ $attempt == 5 ]]; then echo "FAIL $file: 5 attempts"; exit 1; fi
  done
done

cd "$DEST"
if $record; then
  if [[ -s ../../$SUMS ]]; then echo "FAIL $SUMS exists; --record is for the first run only"; exit 1; fi
  sha256sum "${FILES[@]}" >"../../$SUMS"
  echo "wrote $SUMS:"
  cat "../../$SUMS"
else
  if [[ ! -s ../../$SUMS ]]; then echo "FAIL $SUMS is missing: run with --record once"; exit 1; fi
  sha256sum -c "../../$SUMS"
fi
du -sh --apparent-size "${FILES[@]}"
